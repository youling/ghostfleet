package main

import (
	"bufio"
	"errors"
	"fmt"
	"math"
	"os"
	"strconv"
	"strings"
	"syscall"
)

const mib = 1024 * 1024

type nodeBudget struct {
	maxSlots                                 int
	hostMemory, jobMemory, hostDisk, jobDisk uint64
	cpuPressure, memoryPressure              float64
}

type nodeLoad struct {
	memoryTotal, memoryFree, diskTotal, diskFree uint64
	cpuPressure, memoryPressure                  float64
}

func slotsThatFit(total, reserve, perJob uint64, upper int) int {
	if total <= reserve {
		return 0
	}
	return int(min((total-reserve)/perJob, uint64(upper)))
}

// Budget the full peak of every slot against both physical capacity and current headroom.
// Kubelet and the scheduler subtract running and pending allocations from this total.
func (b nodeBudget) capacity(load nodeLoad) int {
	if load.cpuPressure >= b.cpuPressure || load.memoryPressure >= b.memoryPressure {
		return 0
	}
	ceiling := min(
		slotsThatFit(load.memoryTotal, b.hostMemory, b.jobMemory, b.maxSlots),
		slotsThatFit(load.diskTotal, b.hostDisk, b.jobDisk, b.maxSlots),
	)
	return min(
		slotsThatFit(load.memoryFree, b.hostMemory, b.jobMemory, ceiling),
		slotsThatFit(load.diskFree, b.hostDisk, b.jobDisk, ceiling),
	)
}

func readMemory(path string) (total, available uint64, err error) {
	file, err := os.Open(path)
	if err != nil {
		return 0, 0, err
	}
	defer file.Close()
	scanner := bufio.NewScanner(file)
	fields := make(map[string]uint64, 2)
	for scanner.Scan() {
		parts := strings.Fields(scanner.Text())
		if len(parts) < 1 || (parts[0] != "MemTotal:" && parts[0] != "MemAvailable:") {
			continue
		}
		if len(parts) != 3 || parts[2] != "kB" {
			return 0, 0, errors.New("invalid host memory units")
		}
		value, parseErr := strconv.ParseUint(parts[1], 10, 54)
		if parseErr != nil {
			return 0, 0, parseErr
		}
		fields[parts[0]] = value * 1024
	}
	if err := scanner.Err(); err != nil {
		return 0, 0, err
	}
	total, available = fields["MemTotal:"], fields["MemAvailable:"]
	if _, found := fields["MemAvailable:"]; !found || total == 0 || available > total {
		return 0, 0, errors.New("missing or inconsistent host memory counters")
	}
	return total, available, nil
}

func readPressure(path string) (float64, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return 0, err
	}
	for _, line := range strings.Split(string(data), "\n") {
		fields := strings.Fields(line)
		if len(fields) < 2 || fields[0] != "some" {
			continue
		}
		if raw, ok := strings.CutPrefix(fields[1], "avg10="); ok {
			value, err := strconv.ParseFloat(raw, 64)
			if err == nil && value >= 0 && value <= 100 && !math.IsNaN(value) {
				return value, nil
			}
		}
	}
	return 0, fmt.Errorf("missing or invalid PSI avg10 in %s", path)
}

func readLoad(scratch string) (nodeLoad, error) {
	var load nodeLoad
	var err error
	load.memoryTotal, load.memoryFree, err = readMemory("/proc/meminfo")
	if err != nil {
		return nodeLoad{}, err
	}
	load.cpuPressure, err = readPressure("/proc/pressure/cpu")
	if err != nil {
		return nodeLoad{}, err
	}
	load.memoryPressure, err = readPressure("/proc/pressure/memory")
	if err != nil {
		return nodeLoad{}, err
	}
	var fs syscall.Statfs_t
	if err := syscall.Statfs(scratch, &fs); err != nil {
		return nodeLoad{}, err
	}
	load.diskTotal, load.diskFree = fs.Blocks*uint64(fs.Frsize), fs.Bavail*uint64(fs.Frsize)
	if load.diskTotal == 0 || load.diskFree > load.diskTotal {
		return nodeLoad{}, errors.New("invalid node filesystem counters")
	}
	return load, nil
}
