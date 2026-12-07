package main

import (
	"context"
	"strconv"
	"sync"
	"testing"
	"time"

	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	device "k8s.io/kubelet/pkg/apis/deviceplugin/v1beta1"
	resources "k8s.io/kubelet/pkg/apis/podresources/v1"
)

func TestCapacityRequiresFullPeakForEachSlot(t *testing.T) {
	const gib = 1024 * mib
	budget := nodeBudget{maxSlots: 3, hostMemory: 4 * gib, jobMemory: 8 * gib,
		hostDisk: 16 * gib, jobDisk: 24 * gib, cpuPressure: 30, memoryPressure: 5}
	for _, tc := range []struct {
		name         string
		memory, disk uint64
		cpu, memPSI  float64
		expected     int
	}{
		{"room for two", 22 * gib, 120 * gib, 0, 0, 2},
		{"idle runner has not used its memory budget", 18 * gib, 120 * gib, 0, 0, 1},
		{"idle runner has not used its disk budget", 22 * gib, 50 * gib, 0, 0, 1},
		{"host RAM below reserve", 3 * gib, 120 * gib, 0, 0, 0},
		{"storage squeeze", 22 * gib, 39 * gib, 0, 0, 0},
		{"host CPU contention", 22 * gib, 120 * gib, 30, 0, 0},
		{"host memory contention", 22 * gib, 120 * gib, 0, 5, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			load := nodeLoad{32 * gib, tc.memory, 160 * gib, tc.disk, tc.cpu, tc.memPSI}
			if got := budget.capacity(load); got != tc.expected {
				t.Fatalf("capacity = %d, want %d", got, tc.expected)
			}
		})
	}
}

func allocate(s *slots, id string) error {
	_, err := s.Allocate(context.Background(), &device.AllocateRequest{
		ContainerRequests: []*device.ContainerAllocateRequest{{DevicesIds: []string{id}}},
	})
	return err
}

type fakePodResources struct {
	resources.PodResourcesListerClient
	pods []*resources.PodResources
	err  error
}

func (p *fakePodResources) List(context.Context, *resources.ListPodResourcesRequest, ...grpc.CallOption) (*resources.ListPodResourcesResponse, error) {
	if p.err != nil {
		return nil, p.err
	}
	return &resources.ListPodResourcesResponse{PodResources: p.pods}, nil
}

func runnerPod(name, id string) *resources.PodResources {
	container := &resources.ContainerResources{Name: runnerContainer}
	if id != "" {
		container.Devices = []*resources.ContainerDevices{{ResourceName: resourceName, DeviceIds: []string{id}}}
	}
	return &resources.PodResources{Name: name, Namespace: runnerNamespace, Containers: []*resources.ContainerResources{container}}
}

func observePods(t *testing.T, s *slots) {
	t.Helper()
	view, err := s.readPodSlots(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	s.observe(view)
}

func TestGrowthNeedsFreshSamplesAndLossClosesAdmission(t *testing.T) {
	s := slots{budget: nodeBudget{maxSlots: 3}, pods: &fakePodResources{pods: []*resources.PodResources{runnerPod("runner-starting", "")}}}
	s.update(2, time.Now())
	s.update(3, time.Now())
	if status.Code(allocate(&s, "2")) != codes.ResourceExhausted {
		t.Fatal("admitted before stable recovery")
	}
	s.update(2, time.Now())
	if err := allocate(&s, "2"); err != nil {
		t.Fatalf("expected stable capacity of two, got %v", err)
	}
	s.update(2, time.Now().Add(-sampleMaxAge-time.Second))
	if status.Code(allocate(&s, "1")) != codes.ResourceExhausted || s.healthy() != 0 {
		t.Fatal("stale observations must close admission")
	}
}

func TestLateAllocationCannotExceedReducedCapacity(t *testing.T) {
	pods := &fakePodResources{pods: []*resources.PodResources{runnerPod("runner-active", "2"), runnerPod("runner-starting", "")}}
	s := slots{budget: nodeBudget{maxSlots: 3}, available: 3, sampledAt: time.Now(), pods: pods}
	observePods(t, &s)
	s.update(1, time.Now())
	if s.healthy() != slotBit("2") {
		t.Fatal("healthy slot must reflect the actual occupied ID")
	}
	for _, id := range []string{"1", "2", "3"} {
		if status.Code(allocate(&s, id)) != codes.ResourceExhausted {
			t.Fatalf("slot %s admitted after capacity was consumed", id)
		}
	}
	if _, err := s.PreStartContainer(context.Background(), &device.PreStartContainerRequest{DevicesIds: []string{"2"}}); err != nil {
		t.Fatalf("already committed pod may start after a reduction: %v", err)
	}
}

func TestPendingGrantsConsumeCapacityUntilKubeletReconciles(t *testing.T) {
	pods := &fakePodResources{pods: []*resources.PodResources{runnerPod("runner-first", "")}}
	s := slots{budget: nodeBudget{maxSlots: 3}, available: 1, sampledAt: time.Now(), pods: pods}
	var group sync.WaitGroup
	accepted := make(chan string, 3)
	for i := 1; i <= 3; i++ {
		group.Add(1)
		go func(id string) {
			defer group.Done()
			if allocate(&s, id) == nil {
				accepted <- id
			}
		}(strconv.Itoa(i))
	}
	group.Wait()
	close(accepted)
	if len(accepted) != 1 {
		t.Fatalf("accepted %d grants for one slot", len(accepted))
	}
	id := <-accepted
	if _, err := s.PreStartContainer(context.Background(), &device.PreStartContainerRequest{DevicesIds: []string{id}}); err != nil {
		t.Fatal(err)
	}
	pods.pods = []*resources.PodResources{runnerPod("runner-second", "")}
	if err := allocate(&s, id); err != nil {
		t.Fatalf("a finished pod that ran between snapshots must release its slot: %v", err)
	}
	pods.pods = []*resources.PodResources{runnerPod("runner-second", id)}
	observePods(t, &s)
	if len(s.pending) != 0 || s.observed != slotBit(id) {
		t.Fatal("kubelet confirmation must replace the pending grant without double-charging")
	}
}

func TestCanceledGrantIsReclaimedWithoutExpiringAStartingRunner(t *testing.T) {
	pods := &fakePodResources{pods: []*resources.PodResources{runnerPod("runner-booting", "")}}
	s := slots{budget: nodeBudget{maxSlots: 2}, available: 1, sampledAt: time.Now(), pods: pods}
	if err := allocate(&s, "1"); err != nil {
		t.Fatal(err)
	}
	pods.pods = append(pods.pods, runnerPod("runner-later", ""))
	for range 30 {
		observePods(t, &s)
	}
	if status.Code(allocate(&s, "1")) != codes.ResourceExhausted {
		t.Fatal("a Runner still starting must retain its slot without a visible device binding")
	}

	pods.pods = []*resources.PodResources{runnerPod("runner-later", "")}
	if err := allocate(&s, "1"); err != nil {
		t.Fatalf("canceled Runner must release its slot even with another pending Pod: %v", err)
	}
	pods.pods = nil
	observePods(t, &s)
	if s.held() != 0 {
		t.Fatal("a healthy empty snapshot must clear the canceled Runner reservation")
	}
}

func TestUnavailablePodResourcesCannotClearAGrant(t *testing.T) {
	pods := &fakePodResources{pods: []*resources.PodResources{runnerPod("runner-starting", "")}}
	s := slots{budget: nodeBudget{maxSlots: 2}, available: 2, sampledAt: time.Now(), pods: pods}
	if err := allocate(&s, "1"); err != nil {
		t.Fatal(err)
	}
	pods.err = status.Error(codes.Unavailable, "pod resources unavailable")
	if status.Code(allocate(&s, "2")) != codes.Unavailable {
		t.Fatal("an unavailable resource view must reject new allocation")
	}
	if s.held() != slotBit("1") {
		t.Fatal("a failed read must preserve the pending grant")
	}
}
