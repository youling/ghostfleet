// runner2-node-slots advertises node-local CI capacity without cluster API credentials.
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"log"
	"math/bits"
	"net"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"sync"
	"syscall"
	"time"

	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/status"
	device "k8s.io/kubelet/pkg/apis/deviceplugin/v1beta1"
	resources "k8s.io/kubelet/pkg/apis/podresources/v1"
)

const (
	resourceName    = "ghostfleet.youling.github.io/runner-slot"
	runnerNamespace = "ghostfleet-runners"
	runnerContainer = "runner"
	socketName      = "runner2-node-slots.sock"
	podSocket       = "/var/lib/kubelet/pod-resources/kubelet.sock"
	sampleInterval  = 3 * time.Second
	sampleMaxAge    = 8 * time.Second
	recoveryReads   = 3
)

type slots struct {
	device.UnimplementedDevicePluginServer
	budget    nodeBudget
	scratch   string
	pods      resources.PodResourcesListerClient
	mu        sync.Mutex
	available int
	sampledAt time.Time
	observed  uint64
	pending   map[uint64]map[string]struct{}
	started   uint64
	recovery  int
	streak    int
}

func slotBit(id string) uint64 {
	index, err := strconv.Atoi(id)
	if err != nil || index < 1 || index > 64 || strconv.Itoa(index) != id {
		return 0
	}
	return uint64(1) << (index - 1)
}

type podSlots struct {
	allocated uint64
	starting  map[string]struct{}
}

func (s *slots) readPodSlots(ctx context.Context) (podSlots, error) {
	timeout, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	list, err := s.pods.List(timeout, &resources.ListPodResourcesRequest{})
	if err != nil {
		return podSlots{}, err
	}
	view := podSlots{starting: make(map[string]struct{})}
	for _, pod := range list.GetPodResources() {
		for _, container := range pod.GetContainers() {
			var assigned uint64
			for _, binding := range container.GetDevices() {
				if binding.GetResourceName() == resourceName {
					for _, id := range binding.GetDeviceIds() {
						bit := slotBit(id)
						if bit == 0 || (view.allocated|assigned)&bit != 0 {
							return podSlots{}, errors.New("kubelet reported an invalid or duplicate runner slot")
						}
						assigned |= bit
					}
				}
			}
			view.allocated |= assigned
			if assigned == 0 && pod.GetNamespace() == runnerNamespace && container.GetName() == runnerContainer {
				view.starting[pod.GetName()] = struct{}{}
			}
		}
	}
	return view, nil
}

func (s *slots) sample(ctx context.Context) {
	started := time.Now()
	load, loadErr := readLoad(s.scratch)
	s.mu.Lock()
	defer s.mu.Unlock()
	view, allocErr := s.readPodSlots(ctx)
	var desired int
	if err := errors.Join(allocErr, loadErr); err != nil {
		log.Printf("capacity sample failed: %v", err)
	} else {
		desired = s.budget.capacity(load)
	}
	if allocErr == nil {
		s.observe(view)
	}
	s.update(desired, started)
}

func (s *slots) observe(view podSlots) {
	s.observed = view.allocated
	for bit, candidates := range s.pending {
		for pod := range candidates {
			if _, stillStarting := view.starting[pod]; !stillStarting {
				delete(candidates, pod)
			}
		}
		// The binding supersedes the pending grant. PreStart also proves kubelet
		// committed it, even if the Pod both started and ended between reads.
		if (view.allocated|s.started)&bit != 0 || len(candidates) == 0 {
			delete(s.pending, bit)
		}
	}
	s.started = 0
}

func (s *slots) held() uint64 {
	held := s.observed | s.started
	for bit := range s.pending {
		held |= bit
	}
	return held
}

func (s *slots) update(desired int, observed time.Time) {
	previous := s.available
	s.sampledAt = observed
	if desired <= s.available {
		s.available = desired
		s.streak = 0
	} else {
		if s.streak == 0 {
			s.recovery = desired
		} else {
			s.recovery = min(s.recovery, desired)
		}
		s.streak++
		if s.streak >= recoveryReads {
			s.available, s.streak = s.recovery, 0
		}
	}
	if previous != s.available {
		log.Printf("available slot capacity %d -> %d", previous, s.available)
	}
}

func (s *slots) capacity() int {
	if time.Since(s.sampledAt) > sampleMaxAge {
		return 0
	}
	return s.available
}

func (s *slots) healthy() uint64 {
	remaining := s.capacity()
	held := s.held()
	var result uint64
	for _, group := range [...]uint64{held, ^held} {
		for i := 0; i < s.budget.maxSlots && remaining > 0; i++ {
			bit := uint64(1) << i
			if group&bit != 0 {
				result |= bit
				remaining--
			}
		}
	}
	return result
}

func (s *slots) GetDevicePluginOptions(context.Context, *device.Empty) (*device.DevicePluginOptions, error) {
	return &device.DevicePluginOptions{PreStartRequired: true}, nil
}

func (s *slots) ListAndWatch(_ *device.Empty, stream device.DevicePlugin_ListAndWatchServer) error {
	ticker := time.NewTicker(time.Second)
	defer ticker.Stop()
	var previous uint64
	first := true
	for {
		s.mu.Lock()
		current := s.healthy()
		s.mu.Unlock()
		if first || current != previous {
			devices := make([]*device.Device, 0, s.budget.maxSlots)
			for i := 1; i <= s.budget.maxSlots; i++ {
				health := device.Unhealthy
				if current&(uint64(1)<<(i-1)) != 0 {
					health = device.Healthy
				}
				devices = append(devices, &device.Device{ID: strconv.Itoa(i), Health: health})
			}
			if err := stream.Send(&device.ListAndWatchResponse{Devices: devices}); err != nil {
				return err
			}
			previous, first = current, false
		}
		select {
		case <-stream.Context().Done():
			return stream.Context().Err()
		case <-ticker.C:
		}
	}
}

func (s *slots) Allocate(ctx context.Context, request *device.AllocateRequest) (*device.AllocateResponse, error) {
	containers := request.GetContainerRequests()
	if len(containers) != 1 || len(containers[0].GetDevicesIds()) != 1 {
		return nil, status.Error(codes.InvalidArgument, "each runner container needs exactly one slot")
	}
	bit := slotBit(containers[0].GetDevicesIds()[0])
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := ctx.Err(); err != nil {
		return nil, status.FromContextError(err).Err()
	}
	if bit == 0 || s.capacity() == 0 {
		return nil, status.Error(codes.ResourceExhausted, "slot unavailable at current host load")
	}
	// Kubelet 1.35 publishes the Pod before admission calls Allocate. List
	// includes its containers before their device bindings become visible.
	// Allocate carries no Pod identity, so retain every plausible claimant
	// seen in this read until it disappears, gets a binding, or starts.
	view, err := s.readPodSlots(ctx)
	if err != nil {
		return nil, status.Errorf(codes.Unavailable, "read kubelet pod resources: %v", err)
	}
	s.observe(view)
	held := s.held()
	if held&bit != 0 || s.healthy()&bit == 0 || bits.OnesCount64(held) >= s.capacity() {
		return nil, status.Error(codes.ResourceExhausted, "slot unavailable at current host load")
	}
	if len(view.starting) == 0 {
		return nil, status.Error(codes.Unavailable, "no starting Runner visible in kubelet pod resources")
	}
	if s.pending == nil {
		s.pending = make(map[uint64]map[string]struct{})
	}
	s.pending[bit] = view.starting
	return &device.AllocateResponse{ContainerResponses: []*device.ContainerAllocateResponse{{}}}, nil
}

func (s *slots) PreStartContainer(_ context.Context, request *device.PreStartContainerRequest) (*device.PreStartContainerResponse, error) {
	ids := request.GetDevicesIds()
	if len(ids) != 1 || slotBit(ids[0]) == 0 {
		return nil, status.Error(codes.InvalidArgument, "expected one runner slot")
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	bit := slotBit(ids[0])
	// A previous kubelet admission may be completing during a plugin restart.
	s.started |= bit
	return &device.PreStartContainerResponse{}, nil
}

func unixClient(path string) (*grpc.ClientConn, error) {
	return grpc.NewClient("unix://"+path, grpc.WithTransportCredentials(insecure.NewCredentials()))
}

func (s *slots) run(ctx context.Context) error {
	path := filepath.Join(device.DevicePluginPath, socketName)
	lock, err := os.OpenFile(filepath.Join(device.DevicePluginPath, "runner2-node-slots.lock"), os.O_CREATE|os.O_RDWR, 0600)
	if err != nil {
		return err
	}
	defer lock.Close()
	if err := syscall.Flock(int(lock.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		return fmt.Errorf("node slots already running: %w", err)
	}
	if entry, err := os.Lstat(path); err == nil {
		if entry.Mode()&os.ModeSocket == 0 {
			return errors.New("plugin socket path is not a unix socket")
		}
		if err := os.Remove(path); err != nil {
			return err
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return err
	}
	listener, err := net.Listen("unix", path)
	if err != nil {
		return err
	}
	defer listener.Close()
	if err := os.Chmod(path, 0600); err != nil {
		return err
	}
	server := grpc.NewServer()
	defer server.Stop()
	device.RegisterDevicePluginServer(server, s)
	serverErrors := make(chan error, 1)
	go func() { serverErrors <- server.Serve(listener) }()

	kubelet, err := unixClient(device.KubeletSocket)
	if err != nil {
		return err
	}
	defer kubelet.Close()
	register, cancel := context.WithTimeout(ctx, 5*time.Second)
	_, err = device.NewRegistrationClient(kubelet).Register(register, &device.RegisterRequest{
		Version: device.Version, Endpoint: socketName, ResourceName: resourceName,
	})
	cancel()
	if err != nil {
		return err
	}
	log.Printf("registered %s", resourceName)
	ticker := time.NewTicker(sampleInterval)
	defer ticker.Stop()
	for {
		s.sample(ctx)
		select {
		case <-ctx.Done():
			return nil
		case err := <-serverErrors:
			return err
		case <-ticker.C:
			if _, err := os.Stat(path); err != nil {
				return fmt.Errorf("kubelet removed plugin socket: %w", err)
			}
		}
	}
}

func main() {
	maxSlots := flag.Int("max-slots", 3, "maximum advertised slots before applying the node budgets")
	hostMemory := flag.Uint64("host-memory-mib", 4096, "memory retained for the host")
	jobMemory := flag.Uint64("job-memory-mib", 0, "largest runner container memory limit allowed on this node")
	hostDisk := flag.Uint64("host-disk-mib", 0, "temporary filesystem space retained for the host")
	jobDisk := flag.Uint64("job-disk-mib", 0, "largest runner container ephemeral-storage limit allowed on this node")
	cpuPressure := flag.Float64("cpu-pressure", 30, "stop admitting at this CPU PSI some avg10 percentage")
	memoryPressure := flag.Float64("memory-pressure", 5, "stop admitting at this memory PSI some avg10 percentage")
	scratch := flag.String("scratch", "", "existing filesystem path that backs K3s ephemeral storage")
	flag.Parse()
	const maxMiB = 1024 * 1024 * 1024
	if *maxSlots < 1 || *maxSlots > 64 || *scratch == "" || !filepath.IsAbs(*scratch) ||
		*hostMemory == 0 || *jobMemory == 0 || *hostDisk == 0 || *jobDisk == 0 ||
		max(*hostMemory, *jobMemory, *hostDisk, *jobDisk) > maxMiB ||
		!(*cpuPressure > 0 && *cpuPressure <= 100 && *memoryPressure > 0 && *memoryPressure <= 100) {
		log.Fatal("invalid node slot budget or pressure threshold")
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	pods, err := unixClient(podSocket)
	if err != nil {
		log.Fatal(err)
	}
	defer pods.Close()
	s := slots{scratch: *scratch, pods: resources.NewPodResourcesListerClient(pods), budget: nodeBudget{
		maxSlots: *maxSlots, hostMemory: *hostMemory * mib, jobMemory: *jobMemory * mib,
		hostDisk: *hostDisk * mib, jobDisk: *jobDisk * mib, cpuPressure: *cpuPressure, memoryPressure: *memoryPressure,
	}}
	if err := s.run(ctx); err != nil {
		log.Fatal(err)
	}
}
