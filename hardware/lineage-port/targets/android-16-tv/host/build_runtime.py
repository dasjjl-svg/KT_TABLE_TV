import os
import json
from pathlib import Path
import re
import signal
import subprocess
import time


VM_DISK = Path('${WORKSPACE_ROOT}/lima/ctpie/disk')
VZ_EXECUTABLE = '/System/Library/Frameworks/Virtualization.framework/Versions/A/XPCServices/com.apple.Virtualization.VirtualMachine.xpc/Contents/MacOS/com.apple.Virtualization.VirtualMachine'


class BuildInterrupted(Exception):
    def __init__(self, signum):
        self.signum = signum
        super().__init__('Offline build interrupted by signal ' + str(signum))


class StopRequest:
    def __init__(self):
        self.signum = None
        self.previous = {}

    def receive(self, signum, frame):
        if self.signum is None:
            self.signum = signum

    def install(self):
        for signum in (signal.SIGINT, signal.SIGTERM):
            self.previous[signum] = signal.signal(signum, self.receive)

    def check(self):
        if self.signum is not None:
            raise BuildInterrupted(self.signum)

    def restore(self):
        for signum, previous in self.previous.items():
            signal.signal(signum, previous)


def reap_process_group(process):
    if process is None or process.poll() is not None:
        return True
    for wait_seconds, next_signal in ((15, signal.SIGTERM), (10, signal.SIGKILL), (10, None)):
        try:
            process.wait(timeout=wait_seconds)
            return process.poll() is not None
        except subprocess.TimeoutExpired:
            if next_signal is not None:
                try:
                    os.killpg(process.pid, next_signal)
                except ProcessLookupError:
                    pass
    return process.poll() is not None


def container_absent(guest, container):
    result = guest('sudo', '-n', 'nerdctl', 'ps', '-a', '--format', '{{.Names}}', check=False, timeout=30)
    if result.returncode != 0:
        raise RuntimeError('Cannot verify container absence')
    names = result.stdout.splitlines()
    if any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', name) for name in names):
        raise RuntimeError('Unexpected container listing')
    return container not in names


def stop_container(guest, container, process, attempted, reap=reap_process_group, absent=None):
    result = {'container_absent': False, 'termination_verified': False}
    errors = []
    for attempt in range(2 if attempted else 1):
        if attempted:
            try:
                removed = guest('sudo', '-n', 'nerdctl', 'rm', '-f', container, check=False, timeout=30)
                result['container_remove_exit_code'] = removed.returncode
            except Exception as error:
                errors.append('remove attempt %d: %s' % (attempt + 1, error))
        if attempt == 0:
            try:
                result['wrapper_terminated'] = reap(process)
            except Exception as error:
                result['wrapper_terminated'] = False
                errors.append('wrapper termination: ' + str(error))
        try:
            result['container_absent'] = absent(container) if absent else container_absent(guest, container)
        except Exception as error:
            errors.append('listing attempt %d: %s' % (attempt + 1, error))
        if result['container_absent']:
            break
    result['termination_verified'] = result['container_absent'] and result.get('wrapper_terminated', False)
    if errors:
        result['termination_errors'] = errors
    return result


def host_query(argv):
    return subprocess.run(argv, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          check=True, timeout=10).stdout


def descriptor_count(output):
    lines = output.splitlines()
    descriptors = [line for line in lines if re.fullmatch(r'f(?:[0-9]+|\*[0-9]+)', line)]
    if not descriptors:
        raise RuntimeError('No VZ file descriptors returned by lsof')
    return len(descriptors)


class VzMetadataGuard:
    def __init__(self, guest, max_evictions=128, query=host_query, clock=time.monotonic, sleep=time.sleep, container=None):
        if type(max_evictions) is not int or not 1 <= max_evictions <= 4096:
            raise ValueError('Invalid metadata eviction budget')
        self.guest, self.query, self.clock, self.sleep = guest, query, clock, sleep
        self.max_evictions = max_evictions
        if container is not None and not re.fullmatch(r'ct1105-a16-[A-Za-z0-9_.-]+', container):
            raise ValueError('Unexpected build container identity')
        self.container = container
        self.pid = None
        self.next_check = 0
        self.state = {'vm_disk': str(VM_DISK), 'interval_seconds': 1, 'threshold_fd': 8000,
                      'drain_target_fd': 5000, 'container': container,
                      'max_evictions': max_evictions, 'sample_count': 0, 'peak_fd': 0, 'evictions': [],
                      'scope': 'ctpie guest metadata cache only; no source writes or host limit changes'}

    def identify(self):
        raw = self.query(['lsof', '-nP', '-t', str(VM_DISK)])
        entries = raw.splitlines()
        if not entries or any(not re.fullmatch(r'[1-9][0-9]*', value) for value in entries):
            raise RuntimeError('Cannot identify the ctpie disk owner')
        owners = set(map(int, entries))
        if len(owners) != 1:
            raise RuntimeError('ctpie disk has multiple process owners')
        pid = owners.pop()
        identity = self.query(['ps', '-p', str(pid), '-o', 'comm=']).strip()
        if identity != VZ_EXECUTABLE:
            raise RuntimeError('ctpie disk owner is not the expected VZ service')
        if self.pid is not None and self.pid != pid:
            raise RuntimeError('ctpie VZ process changed during build')
        self.pid = pid
        self.state['pid'] = pid
        return pid

    def sample(self):
        pid = self.identify()
        raw = self.query(['lsof', '-nP', '-p', str(pid), '-Ff'])
        count = descriptor_count(raw)
        self.state['sample_count'] += 1
        self.state['last_fd'] = count
        self.state['peak_fd'] = max(count, self.state['peak_fd'])
        return count

    def container_state(self):
        if self.container is None:
            return None
        result = self.guest('sudo', '-n', 'nerdctl', 'inspect', '--format', '{{.Id}} {{json .State}}',
                            self.container, check=False, timeout=15)
        if result.returncode != 0:
            if container_absent(self.guest, self.container):
                return None
            raise RuntimeError('Cannot inspect the build container')
        identity, separator, raw = result.stdout.strip().partition(' ')
        if not separator or not re.fullmatch(r'[0-9a-f]{64}', identity):
            raise RuntimeError('Unexpected build container inspect output')
        value = json.loads(raw)
        if (not isinstance(value, dict) or type(value.get('Running')) is not bool
                or type(value.get('Paused')) is not bool):
            raise RuntimeError('Unexpected build container state')
        return {'id': identity, 'running': value['Running'], 'paused': value['Paused']}

    def resume_owned(self, identity, event):
        current = self.container_state()
        if current is None:
            event['resume_status'] = 'container_absent'
            return
        if current['id'] != identity:
            raise RuntimeError('Build container identity changed while paused')
        if current['paused']:
            self.guest('sudo', '-n', 'nerdctl', 'unpause', self.container, check=False, timeout=15)
            current = self.container_state()
            if current is not None and (current['id'] != identity or current['paused']):
                raise RuntimeError('Build container remains paused or changed identity')
        event['resume_status'] = 'unpaused_or_stopped'

    def evict(self, event):
        current = self.container_state()
        if current is not None and current['paused']:
            raise RuntimeError('Build container was already paused; preserving its state')
        attempted = current is not None and current['running']
        event['pause_attempted'] = attempted
        try:
            if attempted:
                self.guest('sudo', '-n', 'nerdctl', 'pause', self.container, check=False, timeout=15)
                paused = self.container_state()
                if paused is not None and (paused['id'] != current['id'] or (paused['running'] and not paused['paused'])):
                    raise RuntimeError('Build container did not pause')
            result = self.guest('sudo', '-n', 'sh', '-c', 'echo 2 > /proc/sys/vm/drop_caches', timeout=30)
            if result.returncode != 0:
                raise RuntimeError('ctpie metadata cache eviction failed')
            event['drain_samples'] = []
            for index in range(6):
                after = self.sample()
                event['drain_samples'].append(after)
                event['after_fd'] = after
                if after < self.state['drain_target_fd']:
                    event['status'] = 'completed'
                    return
                if index < 5:
                    self.sleep(1)
            raise RuntimeError('ctpie metadata pressure did not drain while build was paused')
        finally:
            if attempted:
                self.resume_owned(current['id'], event)

    def check(self, force=False):
        if not force and self.clock() < self.next_check:
            return self.state
        before = self.sample()
        if before >= self.state['threshold_fd']:
            if len(self.state['evictions']) >= self.max_evictions:
                raise RuntimeError('ctpie metadata eviction budget exhausted')
            event = {'before_fd': before, 'status': 'requested'}
            self.state['evictions'].append(event)
            self.evict(event)
        self.next_check = self.clock() + self.state['interval_seconds']
        return self.state
