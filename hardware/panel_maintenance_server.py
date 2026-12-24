import argparse
import base64
import fcntl
import hashlib
import importlib.util
import ipaddress
import json
import os
import re
import secrets
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
RUNTIME = ROOT / 'runtime/panel-maintenance'
BACKUP_CONFIG = ROOT / 'runtime/system-backup/config.json'
TOOLS = ROOT / 'hardware/tooling/android/build35'
JAVA = Path('/opt/homebrew/opt/openjdk/bin/java')
OPENSSL = '/usr/bin/openssl'
PORT = 4186
PACKAGE = 'dev.mimi.homepanel'
REPORT_PACKAGES = {PACKAGE, 'net.quber.afactorymode'}
LEGACY_SIGNER = '683fce85cc045499496cc8197610adf5a914c6dc655318d087d1a9ce13092bf0'
PLATFORM_SIGNER = 'c8a2e9bccf597c2fb6dc66bee293fc13f2fc47ec77bc6b2b0d52c11f51192ab8'
PLATFORM_FIRST_VERSION = 40
MAX_APK = 2 * 1024 * 1024
MAX_REPORT = 32768
MAX_HOME_REPORT = 8192
MAX_STARTUP_REPORT = 8192
MAX_CRASH_REPORT = 8192
MAX_CRASH_EVIDENCE = 4096
MAX_UART_REPORT = 4096
MAX_FACTORY_OVERLAY_REPORT = 4096
MAX_CONSOLE_REPORT = 4096
MAX_BOOT_READINESS_REPORT = 32768
BOOT_READINESS_HISTORY_LIMIT = 32
MAX_BOOT_READINESS_HISTORY = 16384
MAX_MEDIA_CAPABILITIES_REPORT = 32768
MAX_MEDIA_CAPABILITIES_SNAPSHOT = 16384
MEDIA_CAPABILITIES_HISTORY_LIMIT = 32
MAX_MEDIA_CAPABILITIES_HISTORY = 16384
MEDIA_PACKAGES = {
    'com.netflix.bolt', 'com.netflix.dial', 'com.netflix.mediaclient', 'com.netflix.ninja',
    'laftel.net.laftel', 'net.laftel.tvapp.gts', 'com.coupang.mobile.play',
    'com.google.android.youtube', 'com.google.android.youtube.tv',
    'com.google.android.apps.youtube.music', 'com.google.android.youtube.tvmusic',
    'com.android.browser', 'com.android.webview', 'com.google.android.webview',
}
MEDIA_MIMES = {'video/avc', 'video/x-vnd.on2.vp9', 'video/hevc', 'audio/mp4a-latm', 'audio/opus'}
FACTORY_OVERLAY_HISTORY_LIMIT = 16
MAX_RELEASE = 8192
MAX_RETURN_HOME = 1024
RETURN_HOME_TTL = 120
MAX_SERVER_LIFETIME = 315360000
RETURN_HOME_SOURCES = frozenset({'web', 'ha', 'voice', 'cli'})
VOICE_WAKE_PREFIXES = ('기가지니야', '기가지니', '지니야', '헤이구글', '오케이구글', '시리야')
VOICE_SUFFIXES = frozenset({'', '해', '해줘', '해요', '해주세요', '하자', '해라', '실행', '실행해', '실행해줘', '이동'})
VOICE_IGNORED_PUNCTUATION = frozenset('.,!?~·\'"()[]<>-_/\\:;“”‘’')
STARTUP_PROPERTIES = {'sys.boot_completed', 'persist.sys.qb.enable', 'persist.sys.qb.flag',
                      'persist.sys.firstboot.flag', 'ro.boot.bootreason'}
STARTUP_PACKAGES = {'dev.mimi.homepanel', 'net.quber.afactorymode', 'com.kt.gigagenie.launcher'}
STARTUP_COMPONENTS = {'dev.mimi.homepanel/net.quber.afactorymode.AFactoryModeMainActivity',
                      'dev.mimi.homepanel/net.quber.afactorymode.MaintenanceService',
                      'dev.mimi.homepanel/net.quber.afactorymode.PanelBootReceiver',
                      'com.kt.gigagenie.launcher/com.kt.gigagenie.launcher.ui.GreetingActivity'}
CRASH_TAGS = {'data_app_crash', 'data_app_anr', 'data_app_native_crash'}
UART_REASONS = {'uart_roundtrip_confirmed', 'uart_already_started', 'uart_preflight',
                'uart_console_active', 'uart_console_unavailable', 'uart_native_library',
                'uart_native_result', 'uart_native_preflight', 'uart_device_identity', 'uart_open',
                'uart_device_changed', 'uart_probe_busy', 'uart_signal_guard', 'uart_termios_read',
                'uart_baud_set', 'uart_termios_set', 'uart_termios_readback', 'uart_ready_write',
                'uart_timeout', 'uart_cancelled', 'uart_read_poll', 'uart_read', 'uart_input_limit',
                'uart_ack_write', 'uart_termios_restore_failed', 'uart_signal_restore_failed',
                'uart_helper_unavailable', 'uart_attempt_interrupted'}
FACTORY_OVERLAY_REASONS = {'overlay_absent', 'overlay_dismissed', 'overlay_preflight',
                           'overlay_bdinfo_not_ready', 'overlay_factory_flag', 'overlay_dump_failed',
                           'overlay_window_guard', 'overlay_package_guard', 'overlay_process_guard',
                           'overlay_process_changed', 'overlay_service_guard', 'overlay_service_stop',
                           'overlay_signal_failed', 'overlay_not_cleared', 'overlay_deadline',
                           'overlay_helper_unavailable', 'overlay_attempt_interrupted'}
FACTORY_OVERLAY_BDINFO_STATES = {'unobserved', 'present_deviceid', 'missing', 'unreadable',
                                'short', 'empty_deviceid', 'placeholder', 'malformed'}
FACTORY_OVERLAY_FLAG_STATES = {'unobserved', 'absent', 'present', 'unreadable'}
JAVA_IDENTIFIER = r'[A-Za-z_$][A-Za-z0-9_$]*'
QUALIFIED_IDENTIFIER = JAVA_IDENTIFIER + r'(?:\.' + JAVA_IDENTIFIER + r')*'
DIGEST = r'[0-9a-f]{64}'
IDENTIFIER = r'[0-9a-f]{32}'
_SPEC = importlib.util.spec_from_file_location('panel_receiver_base', ROOT / 'hardware/kt_apk_receiver.py')
BASE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(BASE)
NOFOLLOW = BASE.NOFOLLOW | os.O_NONBLOCK


def encoded(value):
    return json.dumps(value, separators=(',', ':'), sort_keys=True, allow_nan=False).encode('utf-8')


def read_private(parent, name, maximum):
    descriptor = os.open(name, os.O_RDONLY | NOFOLLOW, dir_fd=parent)
    try:
        before = BASE.private_file_info(descriptor)
        if not 0 <= before.st_size <= maximum:
            raise ValueError('file size')
        chunks, remaining = [], before.st_size + 1
        while remaining:
            chunk = os.read(descriptor, min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b''.join(chunks)
        after = BASE.private_file_info(descriptor, len(raw))
        if len(raw) != before.st_size or before.st_mtime_ns != after.st_mtime_ns:
            raise ValueError('file changed')
        return raw
    finally:
        os.close(descriptor)


def write_file(parent, name, raw, replace=False):
    temporary = '.pending-' + secrets.token_hex(16)
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o600, dir_fd=parent)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if replace:
            try:
                read_private(parent, name, MAX_REPORT)
            except FileNotFoundError:
                pass
            os.replace(temporary, name, src_dir_fd=parent, dst_dir_fd=parent)
        else:
            try:
                os.link(temporary, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            except FileExistsError:
                if read_private(parent, name, len(raw)) != raw:
                    raise ValueError('immutable file conflict')
        os.fsync(parent)
    finally:
        try:
            os.unlink(temporary, dir_fd=parent)
        except FileNotFoundError:
            pass


def validate_config(data):
    data = BASE.validate_config(data)
    if data['port'] != PORT:
        raise ValueError('maintenance port')
    for key in ('host', 'device'):
        address = ipaddress.IPv4Address(data[key])
        if not address.is_private or address.is_loopback or address.is_link_local or address.is_reserved:
            raise ValueError('private LAN IPv4 required')
    if data['host'] == data['device']:
        raise ValueError('host and device must differ')
    return data


def load_config(runtime):
    parent = BASE.directory_fd(Path(runtime).absolute(), private=True)
    try:
        return validate_config(BASE.strict_json(read_private(parent, 'config.json', 4096)))
    finally:
        os.close(parent)


def command(args, data=None, descriptors=(), timeout=30):
    result = subprocess.run([str(arg) for arg in args], input=data, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, pass_fds=descriptors, timeout=timeout,
                            check=False)
    if result.returncode or len(result.stdout) > 1024 * 1024:
        raise ValueError('verification tool failed')
    return result.stdout


def key_pair(runtime_fd):
    private = read_private(runtime_fd, 'signing.pem', 16384)
    public = read_private(runtime_fd, 'public.der', 4096)
    derived = command([OPENSSL, 'pkey', '-pubout', '-outform', 'DER'], private)
    if not secrets.compare_digest(derived, public):
        raise ValueError('signing key mismatch')
    description = command([OPENSSL, 'pkey', '-pubin', '-inform', 'DER', '-text', '-noout'], public)
    match = re.search(rb'Public-Key:\s*\((\d+) bit\)', description)
    if not match or not 2048 <= int(match[1]) <= 8192 or b'Modulus:' not in description:
        raise ValueError('RSA key required')
    return private, public


def initialize(runtime=RUNTIME, backup_config=BACKUP_CONFIG):
    runtime = Path(runtime).absolute()
    config = BASE.load_config(Path(backup_config).absolute())
    config.update(port=PORT, token=secrets.token_hex(32))
    validate_config(config)
    directory = BASE.directory_fd(runtime, create=True, private=True)
    try:
        existing = set(os.listdir(directory))
        if {'config.json', 'signing.pem', 'public.der'} <= existing:
            validate_config(BASE.strict_json(read_private(directory, 'config.json', 4096)))
            key_pair(directory)
            ensure_ha_return_config(directory)
            return {'ok': True, 'initialized': True, 'created': False}
        if existing:
            raise ValueError('initialization requires empty private directory')
        private = command([OPENSSL, 'genpkey', '-algorithm', 'RSA', '-pkeyopt', 'rsa_keygen_bits:2048'])
        public = command([OPENSSL, 'pkey', '-pubout', '-outform', 'DER'], private)
        write_file(directory, 'signing.pem', private)
        write_file(directory, 'public.der', public)
        write_file(directory, 'config.json', encoded(config))
        key_pair(directory)
        ensure_ha_return_config(directory)
        return {'ok': True, 'initialized': True, 'created': True}
    finally:
        os.close(directory)


def matches_voice_return_command(raw):
    if not isinstance(raw, str) or not raw or len(raw) > 96:
        return False
    chars = []
    for ch in raw:
        code = ord(ch)
        if (code < 32 and ch not in ('\n', '\r', '\t')) or code == 127:
            return False
        if ch.isspace() or ch in VOICE_IGNORED_PUNCTUATION:
            continue
        chars.append(ch.lower())
    text = ''.join(chars)
    if not text or len(text) > 24:
        return False
    for prefix in VOICE_WAKE_PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    if not text.startswith('홈패널로복귀'):
        return False
    return text[len('홈패널로복귀'):] in VOICE_SUFFIXES


def validate_ha_return_config(data):
    if not isinstance(data, dict) or set(data) != {'version', 'token'}:
        raise ValueError('ha return config shape')
    if type(data['version']) is not int or data['version'] != 1:
        raise ValueError('ha return config version')
    if not isinstance(data['token'], str) or re.fullmatch(DIGEST, data['token']) is None:
        raise ValueError('ha return config token')
    return dict(data)


def ensure_ha_return_config(directory):
    try:
        return validate_ha_return_config(BASE.strict_json(read_private(directory, 'ha-return.json', MAX_RETURN_HOME)))
    except FileNotFoundError:
        value = {'version': 1, 'token': secrets.token_hex(32)}
        write_file(directory, 'ha-return.json', encoded(value))
        return value


def validate_return_home_record(data):
    keys = {'schema', 'action', 'id', 'source', 'requestedAt', 'expiresAt'}
    if not isinstance(data, dict) or set(data) != keys:
        raise ValueError('return home shape')
    if type(data['schema']) is not int or data['schema'] != 1 or data['action'] != 'return_home':
        raise ValueError('return home target')
    if not isinstance(data['id'], str) or re.fullmatch(IDENTIFIER, data['id']) is None:
        raise ValueError('return home id')
    if not isinstance(data['source'], str) or data['source'] not in RETURN_HOME_SOURCES:
        raise ValueError('return home source')
    for field in ('requestedAt', 'expiresAt'):
        if type(data[field]) is not int or not 1 <= data[field] <= 4102444800:
            raise ValueError('return home timestamp')
    if data['expiresAt'] <= data['requestedAt'] or data['expiresAt'] - data['requestedAt'] > 600:
        raise ValueError('return home ttl')
    return data


def validate_return_home_request(data, allowed_sources, default_source):
    if not isinstance(data, dict) or not set(data) <= {'source', 'command'}:
        raise ValueError('return request shape')
    command_text = data.get('command')
    if 'command' in data and not matches_voice_return_command(command_text):
        raise ValueError('return voice command mismatch')
    inferred = 'voice' if 'command' in data and 'voice' in allowed_sources else default_source
    source = data.get('source', inferred)
    if not isinstance(source, str) or source not in allowed_sources:
        raise ValueError('return request source')
    return source, command_text


def validate_return_home_ack(data):
    if not isinstance(data, dict) or set(data) != {'schema', 'id'}:
        raise ValueError('return ack shape')
    if type(data['schema']) is not int or data['schema'] != 1:
        raise ValueError('return ack schema')
    if not isinstance(data['id'], str) or re.fullmatch(IDENTIFIER, data['id']) is None:
        raise ValueError('return ack id')
    return data['id']


def is_private_lan_or_loopback(address):
    try:
        parsed = ipaddress.IPv4Address(address)
    except ipaddress.AddressValueError:
        return False
    if (str(parsed) != address or parsed.is_unspecified or parsed.is_multicast
            or parsed.is_link_local or parsed.is_reserved):
        return False
    return parsed.is_private or parsed.is_loopback


def validate_payload(data):
    keys = {'schema', 'action', 'id', 'package', 'versionCode', 'size', 'sha256', 'expiresAt'}
    if not isinstance(data, dict) or set(data) != keys:
        raise ValueError('release shape')
    if type(data['schema']) is not int or data['schema'] != 1 or data['action'] != 'update' or data['package'] != PACKAGE:
        raise ValueError('release target')
    if not isinstance(data['id'], str) or re.fullmatch(IDENTIFIER, data['id']) is None:
        raise ValueError('release id')
    if type(data['versionCode']) is not int or not 1 <= data['versionCode'] <= 2147483647:
        raise ValueError('release version')
    if type(data['size']) is not int or not 4 <= data['size'] <= MAX_APK:
        raise ValueError('release size')
    if not isinstance(data['sha256'], str) or re.fullmatch(DIGEST, data['sha256']) is None:
        raise ValueError('release hash')
    if type(data['expiresAt']) is not int or not 1 <= data['expiresAt'] <= 4102444800:
        raise ValueError('release expiry')
    return data


def validate_report(data):
    keys = {'schema', 'versionCode', 'package', 'status', 'reason', 'releaseId', 'home', 'rootStatus'}
    if not isinstance(data, dict) or set(data) != keys:
        raise ValueError('report shape')
    if type(data['schema']) is not int or data['schema'] != 1:
        raise ValueError('report schema')
    if type(data['versionCode']) is not int or not 1 <= data['versionCode'] <= 2147483647:
        raise ValueError('report version')
    if not isinstance(data['package'], str) or data['package'] not in REPORT_PACKAGES:
        raise ValueError('report package')
    for key, choices in (
            ('status', {'idle', 'checking', 'downloading', 'accepted', 'installed', 'error'}),
            ('home', {'unknown', 'panel', 'other'}), ('rootStatus', {'unknown', 'ok', 'unavailable'})):
        if not isinstance(data[key], str) or data[key] not in choices:
            raise ValueError('report state')
    if not isinstance(data['reason'], str) or re.fullmatch(r'[a-z0-9_]{1,120}', data['reason']) is None:
        raise ValueError('report reason')
    if not isinstance(data['releaseId'], str) or re.fullmatch(r'(?:' + IDENTIFIER + r')?', data['releaseId']) is None:
        raise ValueError('report release')
    return data


def validate_home_report(data):
    if not isinstance(data, dict) or set(data) != {'schema', 'package', 'versionCode', 'home'}:
        raise ValueError('home report shape')
    if type(data['schema']) is not int or data['schema'] != 1 or data['package'] != PACKAGE:
        raise ValueError('home report target')
    if type(data['versionCode']) is not int or not 1 <= data['versionCode'] <= 2147483647:
        raise ValueError('home report version')
    home = data['home']
    if not isinstance(home, dict) or set(home) != {'resolved', 'greetingEnabled', 'candidates', 'preferences'}:
        raise ValueError('home evidence shape')
    BASE.bounded_text(home['resolved'], 256)
    if type(home['greetingEnabled']) is not int or not -1 <= home['greetingEnabled'] <= 4:
        raise ValueError('home greeting state')
    if not isinstance(home['candidates'], list) or len(home['candidates']) > 16:
        raise ValueError('home candidates')
    for component in home['candidates']:
        BASE.bounded_text(component, 256)
    if not isinstance(home['preferences'], list) or len(home['preferences']) > 16:
        raise ValueError('home preferences')
    for preference in home['preferences']:
        if not isinstance(preference, dict) or set(preference) != {'component', 'filter'}:
            raise ValueError('home preference shape')
        BASE.bounded_text(preference['component'], 256)
        BASE.bounded_text(preference['filter'], 2048, lines=True)
    if len(encoded(data)) > MAX_HOME_REPORT:
        raise ValueError('home report size')
    return data


def bounded_integer(value, minimum=-1, maximum=2147483647):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError('evidence integer')


def bounded_strings(value, maximum, length):
    if not isinstance(value, list) or len(value) > maximum:
        raise ValueError('evidence string list')
    for item in value:
        BASE.bounded_text(item, length)


def validate_startup_report(data):
    if not isinstance(data, dict) or set(data) != {'schema', 'package', 'versionCode', 'currentPrefs', 'startup'}:
        raise ValueError('startup report shape')
    if type(data['schema']) is not int or data['schema'] != 1 or data['package'] != PACKAGE:
        raise ValueError('startup report target')
    bounded_integer(data['versionCode'], 1)
    preferences = data['currentPrefs']
    if not isinstance(preferences, dict) or set(preferences) != {'enabled', 'homeAttempted', 'homeConfigurationVersion', 'status', 'reason'}:
        raise ValueError('startup preferences shape')
    if type(preferences['enabled']) is not bool or type(preferences['homeAttempted']) is not bool:
        raise ValueError('startup preference booleans')
    bounded_integer(preferences['homeConfigurationVersion'])
    for name in ('status', 'reason'):
        BASE.bounded_text(preferences[name], 120)
    startup = data['startup']
    if not isinstance(startup, dict) or set(startup) != {'uptimeMs', 'bootId', 'properties', 'packages', 'components',
                                                      'topActivities', 'factoryMarker', 'serviceComponents', 'error'}:
        raise ValueError('startup evidence shape')
    bounded_integer(startup['uptimeMs'], 0, 9223372036854775807)
    BASE.bounded_text(startup['bootId'], 64)
    BASE.bounded_text(startup['error'], 120)
    properties = startup['properties']
    if not isinstance(properties, dict) or set(properties) != STARTUP_PROPERTIES:
        raise ValueError('startup properties')
    for value in properties.values():
        BASE.bounded_text(value, 128)
    packages = startup['packages']
    if not isinstance(packages, list) or len(packages) > 3:
        raise ValueError('startup packages')
    seen = set()
    for package in packages:
        original_keys = {'name', 'installed', 'versionCode', 'firstInstallTime', 'lastUpdateTime', 'enabledState', 'sourceDir'}
        extended_keys = original_keys | {'flags', 'bootPermissionGranted'}
        if not isinstance(package, dict) or set(package) not in (original_keys, extended_keys):
            raise ValueError('startup package shape')
        name = package['name']
        if not isinstance(name, str) or name not in STARTUP_PACKAGES or name in seen:
            raise ValueError('startup package name')
        seen.add(name)
        if type(package['installed']) is not bool:
            raise ValueError('startup installed boolean')
        bounded_integer(package['versionCode'])
        for field in ('firstInstallTime', 'lastUpdateTime'):
            bounded_integer(package[field], -1, 9223372036854775807)
        bounded_integer(package['enabledState'], -1, 4)
        BASE.bounded_text(package['sourceDir'], 256)
        if 'flags' in package:
            bounded_integer(package['flags'], -2147483648)
            if type(package['bootPermissionGranted']) is not bool:
                raise ValueError('startup boot permission')
    components = startup['components']
    if not isinstance(components, list) or len(components) > 4:
        raise ValueError('startup components')
    seen = set()
    for component in components:
        if not isinstance(component, dict) or set(component) != {'name', 'state'}:
            raise ValueError('startup component shape')
        name = component['name']
        if not isinstance(name, str) or name not in STARTUP_COMPONENTS or name in seen:
            raise ValueError('startup component name')
        seen.add(name)
        bounded_integer(component['state'], -1, 4)
    bounded_strings(startup['topActivities'], 5, 256)
    bounded_strings(startup['serviceComponents'], 16, 256)
    marker = startup['factoryMarker']
    if not isinstance(marker, dict) or set(marker) != {'exists', 'uid', 'mode', 'size'}:
        raise ValueError('startup marker shape')
    if type(marker['exists']) is not bool:
        raise ValueError('startup marker boolean')
    bounded_integer(marker['uid'])
    bounded_integer(marker['mode'], -1, 65535)
    bounded_integer(marker['size'], -1, 9223372036854775807)
    if len(encoded(data)) > MAX_STARTUP_REPORT:
        raise ValueError('startup report size')
    return data


def crash_identifier(value, pattern):
    if not isinstance(value, str) or len(value) > 160 or re.fullmatch(pattern, value) is None:
        raise ValueError('crash identifier')


def validate_crash_report(data):
    if not isinstance(data, dict) or set(data) != {'schema', 'package', 'versionCode', 'crash'}:
        raise ValueError('crash report shape')
    if type(data['schema']) is not int or data['schema'] != 1 or data['package'] != PACKAGE:
        raise ValueError('crash report target')
    bounded_integer(data['versionCode'], 1)
    crash = data['crash']
    if not isinstance(crash, dict) or set(crash) != {'entries', 'error'}:
        raise ValueError('crash evidence shape')
    BASE.bounded_text(crash['error'], 120)
    entries = crash['entries']
    if not isinstance(entries, list) or len(entries) > 4:
        raise ValueError('crash entries')
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {'timeMs', 'package', 'tag', 'exception', 'frames'}:
            raise ValueError('crash entry shape')
        bounded_integer(entry['timeMs'], 0, 9223372036854775807)
        if not isinstance(entry['package'], str) or entry['package'] not in REPORT_PACKAGES:
            raise ValueError('crash entry package')
        if not isinstance(entry['tag'], str) or entry['tag'] not in CRASH_TAGS:
            raise ValueError('crash tag')
        crash_identifier(entry['exception'], QUALIFIED_IDENTIFIER)
        frames = entry['frames']
        if not isinstance(frames, list) or len(frames) > 12:
            raise ValueError('crash frames')
        for frame in frames:
            if not isinstance(frame, dict) or set(frame) != {'className', 'methodName', 'fileName', 'lineNumber'}:
                raise ValueError('crash frame shape')
            crash_identifier(frame['className'], QUALIFIED_IDENTIFIER)
            crash_identifier(frame['methodName'], r'(?:' + JAVA_IDENTIFIER + r'|<init>|<clinit>)')
            crash_identifier(frame['fileName'], r'(?:SourceFile|unknown|[A-Za-z0-9_$][A-Za-z0-9_$.-]*\.(?:java|kt|scala))')
            bounded_integer(frame['lineNumber'], -2)
    if len(encoded(crash)) > MAX_CRASH_EVIDENCE or len(encoded(data)) > MAX_CRASH_REPORT:
        raise ValueError('crash report size')
    return data


def validate_uart_report(data):
    if not isinstance(data, dict) or set(data) != {'schema', 'package', 'versionCode', 'result'}:
        raise ValueError('UART report shape')
    if type(data['schema']) is not int or data['schema'] != 1 or data['package'] != PACKAGE:
        raise ValueError('UART report target')
    if type(data['versionCode']) is not int or data['versionCode'] != 50:
        raise ValueError('UART report version')
    result = data['result']
    if not isinstance(result, dict) or set(result) != {'status', 'reason', 'uart'}:
        raise ValueError('UART result shape')
    if not isinstance(result['status'], str) or result['status'] not in {'ok', 'error'}:
        raise ValueError('UART result status')
    if not isinstance(result['reason'], str) or result['reason'] not in UART_REASONS:
        raise ValueError('UART result reason')
    uart = result['uart']
    booleans = {'deviceVerified', 'readyWritten', 'matched', 'ackWritten', 'termiosChanged', 'termiosRestored'}
    keys = {'schema', 'nonce', 'consoleState', 'maximumMs', 'nativeSha256', 'receivedBytes', 'receivedLines'} | booleans
    if not isinstance(uart, dict) or set(uart) != keys:
        raise ValueError('UART evidence shape')
    if type(uart['schema']) is not int or uart['schema'] != 1:
        raise ValueError('UART evidence schema')
    if not isinstance(uart['nonce'], str) or re.fullmatch(r'[0-9a-f]{16}', uart['nonce']) is None:
        raise ValueError('UART evidence nonce')
    if not isinstance(uart['nativeSha256'], str) or re.fullmatch(DIGEST, uart['nativeSha256']) is None:
        raise ValueError('UART native digest')
    if type(uart['maximumMs']) is not int or uart['maximumMs'] != 25000:
        raise ValueError('UART evidence maximum')
    if (not isinstance(uart['consoleState'], str)
            or uart['consoleState'] not in {'unobserved', 'absent', 'stopped', 'active', 'unavailable'}):
        raise ValueError('UART console state')
    if any(type(uart[key]) is not bool for key in booleans):
        raise ValueError('UART evidence boolean')
    for key in ('receivedBytes', 'receivedLines'):
        bounded_integer(uart[key], 0, 4096)
    if uart['receivedLines'] > uart['receivedBytes']:
        raise ValueError('UART received counts')
    if uart['matched'] and (uart['receivedBytes'] < 35 or uart['receivedLines'] < 1):
        raise ValueError('UART matched counts')
    if not uart['readyWritten'] and (uart['receivedBytes'] or uart['receivedLines']):
        raise ValueError('UART preflight counts')
    for effect, prerequisites in (
            ('matched', ('deviceVerified', 'readyWritten')),
            ('ackWritten', ('matched', 'readyWritten')),
            ('readyWritten', ('termiosChanged',)),
            ('termiosChanged', ('deviceVerified',)),
            ('termiosRestored', ('deviceVerified',))):
        if uart[effect] and not all(uart[key] for key in prerequisites):
            raise ValueError('UART evidence ordering')
    if uart['consoleState'] in {'unobserved', 'active', 'unavailable'} and any(uart[key] for key in booleans):
        raise ValueError('UART console preflight')
    if (result['status'] == 'ok') != (result['reason'] == 'uart_roundtrip_confirmed'):
        raise ValueError('UART success reason')
    if result['status'] == 'ok' and not all(uart[key] for key in booleans):
        raise ValueError('UART success evidence')
    if (result['reason'] in {'uart_attempt_interrupted', 'uart_helper_unavailable'}
            and (uart['consoleState'] != 'unobserved' or any(uart[key] for key in booleans)
                 or uart['receivedBytes'] or uart['receivedLines'])):
        raise ValueError('UART interrupted attempt evidence')
    if len(encoded(data)) > MAX_UART_REPORT:
        raise ValueError('UART report size')
    return data


def validate_factory_overlay_report(data):
    if not isinstance(data, dict) or set(data) != {'schema', 'package', 'versionCode', 'result'}:
        raise ValueError('factory overlay report shape')
    if type(data['schema']) is not int or data['schema'] != 1 or data['package'] != PACKAGE:
        raise ValueError('factory overlay report target')
    if type(data['versionCode']) is not int or data['versionCode'] not in {51, 52}:
        raise ValueError('factory overlay report version')
    result = data['result']
    if not isinstance(result, dict) or set(result) != {'status', 'reason', 'overlay'}:
        raise ValueError('factory overlay result shape')
    if not isinstance(result['status'], str) or result['status'] not in {'ok', 'error'}:
        raise ValueError('factory overlay result status')
    if not isinstance(result['reason'], str) or result['reason'] not in FACTORY_OVERLAY_REASONS:
        raise ValueError('factory overlay result reason')
    overlay = result['overlay']
    booleans = {'windowVerified', 'processVerified', 'serviceStopRequested', 'serviceStopped',
                'signalSent', 'processGone', 'windowGone'}
    keys = {'schema', 'bdinfoState', 'factoryFlagState', 'windowCount', 'matchingWindowCount', 'pid'} | booleans
    if not isinstance(overlay, dict) or set(overlay) != keys:
        raise ValueError('factory overlay evidence shape')
    if type(overlay['schema']) is not int or overlay['schema'] != 1:
        raise ValueError('factory overlay evidence schema')
    for key, choices in (('bdinfoState', FACTORY_OVERLAY_BDINFO_STATES),
                         ('factoryFlagState', FACTORY_OVERLAY_FLAG_STATES)):
        if not isinstance(overlay[key], str) or overlay[key] not in choices:
            raise ValueError('factory overlay evidence state')
    for key in ('windowCount', 'matchingWindowCount'):
        bounded_integer(overlay[key], 0, 256)
    bounded_integer(overlay['pid'], 0, 4194304)
    if overlay['matchingWindowCount'] > overlay['windowCount']:
        raise ValueError('factory overlay evidence counts')
    if any(type(overlay[key]) is not bool for key in booleans):
        raise ValueError('factory overlay evidence boolean')
    if overlay['windowVerified'] and (overlay['matchingWindowCount'] < 1 or overlay['pid'] <= 1):
        raise ValueError('factory overlay verified window')
    for effect, prerequisite in (('processVerified', 'windowVerified'),
                                 ('serviceStopRequested', 'processVerified'),
                                 ('serviceStopped', 'serviceStopRequested'),
                                 ('signalSent', 'serviceStopped'), ('processGone', 'signalSent')):
        if overlay[effect] and not overlay[prerequisite]:
            raise ValueError('factory overlay evidence ordering')
    if overlay['serviceStopRequested'] and (overlay['bdinfoState'] != 'present_deviceid'
                                           or overlay['factoryFlagState'] != 'absent'):
        raise ValueError('factory overlay preconditions')
    reason = result['reason']
    if (result['status'] == 'ok') != (reason in {'overlay_absent', 'overlay_dismissed'}):
        raise ValueError('factory overlay success reason')
    if reason == 'overlay_dismissed' and not all(overlay[key] for key in booleans):
        raise ValueError('factory overlay dismissal evidence')
    if reason == 'overlay_absent' and (overlay['matchingWindowCount'] != 0 or overlay['pid'] != 0
                                     or not overlay['windowGone']
                                     or any(overlay[key] for key in booleans - {'windowGone'})):
        raise ValueError('factory overlay absent evidence')
    if overlay['windowGone'] and not overlay['signalSent'] and reason != 'overlay_absent':
        raise ValueError('factory overlay removal evidence')
    if reason in {'overlay_helper_unavailable', 'overlay_attempt_interrupted'}:
        if (overlay['bdinfoState'] != 'unobserved' or overlay['factoryFlagState'] != 'unobserved'
                or overlay['windowCount'] or overlay['matchingWindowCount'] or overlay['pid']
                or any(overlay[key] for key in booleans)):
            raise ValueError('factory overlay fallback evidence')
    if len(encoded(data)) > MAX_FACTORY_OVERLAY_REPORT:
        raise ValueError('factory overlay report size')
    return data


def validate_console_report(data):
    if not isinstance(data, dict) or set(data) != {'schema', 'package', 'versionCode', 'console'}:
        raise ValueError('console report shape')
    if type(data['schema']) is not int or data['schema'] != 1 or data['package'] != PACKAGE:
        raise ValueError('console report target')
    if type(data['versionCode']) is not int or data['versionCode'] != 53:
        raise ValueError('console report version')
    evidence = data['console']
    if not isinstance(evidence, dict) or set(evidence) != {
            'schema', 'status', 'reason', 'procConsoles', 'active', 'bootConsole', 'service', 'nodes'}:
        raise ValueError('console evidence shape')
    if type(evidence['schema']) is not int or evidence['schema'] != 1:
        raise ValueError('console evidence schema')
    status, reason = evidence['status'], evidence['reason']
    reasons = {'console_observed': 'ok', 'console_partial': 'partial',
               'console_preflight': 'error', 'console_helper_unavailable': 'error'}
    if not isinstance(reason, str) or reason not in reasons or reasons[reason] != status:
        raise ValueError('console evidence status')
    name_pattern = r'(?:tty(?:AMA|S|USB|ACM|FIQ)?[0-9]{1,3}|hvc[0-9]{1,3})'

    def name(value):
        if not isinstance(value, str) or re.fullmatch(name_pattern, value) is None:
            raise ValueError('console name')

    def state(value, keys, choices):
        if not isinstance(value, dict) or set(value) != keys:
            raise ValueError('console section shape')
        if not isinstance(value['state'], str) or value['state'] not in choices:
            raise ValueError('console section state')
        return value['state']

    read_states = {'unobserved', 'ok', 'missing', 'unreadable', 'malformed'}
    proc = evidence['procConsoles']
    proc_state = state(proc, {'state', 'entries'}, read_states)
    if not isinstance(proc['entries'], list) or len(proc['entries']) > 8:
        raise ValueError('console entries')
    seen = set()
    for entry in proc['entries']:
        if not isinstance(entry, dict) or set(entry) != {'name', 'major', 'minor', 'enabled', 'preferred'}:
            raise ValueError('console entry shape')
        name(entry['name'])
        if entry['name'] in seen:
            raise ValueError('console duplicate entry')
        seen.add(entry['name'])
        bounded_integer(entry['major'], 0, 4095)
        bounded_integer(entry['minor'], 0, 1048575)
        if type(entry['enabled']) is not bool or type(entry['preferred']) is not bool:
            raise ValueError('console entry boolean')
    if proc_state != 'ok' and proc['entries']:
        raise ValueError('console unavailable entries')
    active = evidence['active']
    active_state = state(active, {'state', 'names'}, read_states)
    if not isinstance(active['names'], list) or len(active['names']) > 8:
        raise ValueError('console active names')
    seen = set()
    for value in active['names']:
        name(value)
        if value in seen:
            raise ValueError('console duplicate active name')
        seen.add(value)
    if active_state != 'ok' and active['names']:
        raise ValueError('console unavailable active names')
    boot = evidence['bootConsole']
    boot_state = state(boot, {'state', 'name'}, {'unobserved', 'ok', 'empty', 'unreadable', 'malformed'})
    if boot_state == 'ok':
        name(boot['name'])
    elif boot['name'] != '':
        raise ValueError('console unavailable boot name')
    service_state = state(evidence['service'], {'state'}, {
        'unobserved', 'absent', 'stopped', 'running', 'restarting', 'stopping', 'unreadable', 'unknown'})
    nodes = evidence['nodes']
    if not isinstance(nodes, dict) or set(nodes) != {'console', 'uart'}:
        raise ValueError('console nodes shape')
    node_states = []
    for key in ('console', 'uart'):
        node = nodes[key]
        node_state = state(node, {'state', 'major', 'minor', 'uid', 'mode'}, {
            'unobserved', 'character', 'missing', 'unreadable', 'not_character'})
        node_states.append(node_state)
        for field, maximum in (('major', 4095), ('minor', 1048575), ('uid', 2147483647), ('mode', 4095)):
            bounded_integer(node[field], 0, maximum)
        if node_state != 'character' and any(node[field] for field in ('major', 'minor', 'uid', 'mode')):
            raise ValueError('console unavailable node metadata')
    complete = (proc_state == 'ok' and active_state == 'ok' and boot_state in {'ok', 'empty'}
                and service_state in {'absent', 'stopped', 'running', 'restarting', 'stopping'}
                and node_states == ['character', 'character'])
    if (status == 'ok') != complete:
        raise ValueError('console completeness')
    if status == 'error' and any(value != 'unobserved' for value in (
            proc_state, active_state, boot_state, service_state, *node_states)):
        raise ValueError('console fallback evidence')
    if len(encoded(evidence)) > 2048 or len(encoded(data)) > MAX_CONSOLE_REPORT:
        raise ValueError('console report size')
    return data


def validate_collection_provenance(provenance):
    if not isinstance(provenance, dict) or set(provenance) != {
            'collectionId', 'collectedAtUnixMs', 'collectionUptimeMs', 'bootContinuity'}:
        raise ValueError('snapshot provenance')
    if not isinstance(provenance['collectionId'], str) or re.fullmatch(IDENTIFIER, provenance['collectionId']) is None:
        raise ValueError('snapshot collection ID')
    bounded_integer(provenance['collectedAtUnixMs'], 0, 253402300799999)
    bounded_integer(provenance['collectionUptimeMs'], 0, 9007199254740991)
    if provenance['bootContinuity'] != 'unverified':
        raise ValueError('snapshot boot continuity')


def validate_media_capabilities_report(data):
    def shape(value, keys):
        if not isinstance(value, dict) or set(value) != set(keys.split(',')):
            raise ValueError('media fields')

    def text(value, pattern):
        if not isinstance(value, str) or re.fullmatch(pattern, value) is None:
            raise ValueError('media text')
        return value

    def rows(value, maximum):
        if not isinstance(value, list) or len(value) > maximum:
            raise ValueError('media rows')
        return value

    shape(data, 'schema,package,versionCode,provenance,snapshot')
    bounded_integer(data['schema'], 1, 1)
    bounded_integer(data['versionCode'], 56, 56)
    if data['package'] != PACKAGE:
        raise ValueError('media package')
    validate_collection_provenance(data['provenance'])
    snapshot = data['snapshot']
    shape(snapshot, 'schema,status,reason,playbackVerified,environment,packages,codecs,drm')
    bounded_integer(snapshot['schema'], 1, 1)
    if snapshot['playbackVerified'] is not False:
        raise ValueError('media playback not verified')
    status = text(snapshot['status'], r'ok|partial|error')
    reason = text(snapshot['reason'], r'media_observed|media_partial|media_preflight|media_helper_unavailable|media_attempt_interrupted')
    environment = snapshot['environment']
    shape(environment, 'state,api,release,model,abis')
    env_state = text(environment['state'], r'unobserved|ok|error')
    bounded_integer(environment['api'], 0, 100)
    text(environment['release'], r'|[A-Za-z0-9][A-Za-z0-9._-]{0,31}')
    text(environment['model'], r'|[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}')
    abis = rows(environment['abis'], 4)
    for abi in abis:
        text(abi, r'[A-Za-z0-9][A-Za-z0-9._-]{0,31}')
    if len(abis) != len(set(abis)):
        raise ValueError('media duplicate ABI')
    if env_state == 'ok':
        if environment['api'] < 1 or not environment['release'] or not environment['model'] or not abis:
            raise ValueError('media environment')
    elif environment['api'] or environment['release'] or environment['model'] or abis:
        raise ValueError('media unavailable environment')
    packages = snapshot['packages']
    shape(packages, 'state,scope,entries')
    package_state = text(packages['state'], r'unobserved|ok|error|limit')
    text(packages['scope'], r'visible_matching_packages')
    entries = rows(packages['entries'], 16)
    if package_state == 'unobserved' and entries:
        raise ValueError('media unavailable packages')
    seen = set()
    for row in entries:
        shape(row, 'name,versionCode,versionName,enabled,launchIntent')
        if not isinstance(row['name'], str) or row['name'] not in MEDIA_PACKAGES or row['name'] in seen:
            raise ValueError('media package allowlist')
        seen.add(row['name'])
        bounded_integer(row['versionCode'], 0, 2147483647)
        text(row['versionName'], r'|[A-Za-z0-9][A-Za-z0-9._+() /-]{0,95}')
        if type(row['enabled']) is not bool or type(row['launchIntent']) is not bool:
            raise ValueError('media package boolean')
    codecs = snapshot['codecs']
    shape(codecs, 'state,entries')
    codec_state = text(codecs['state'], r'unobserved|ok|error|limit')
    entries = rows(codecs['entries'], 32)
    if codec_state == 'unobserved' and entries:
        raise ValueError('media unavailable codecs')
    seen = set()
    for row in entries:
        shape(row, 'name,mime')
        name = text(row['name'], r'[A-Za-z0-9][A-Za-z0-9._-]{0,95}')
        mime = row['mime']
        if not isinstance(mime, str) or mime not in MEDIA_MIMES or (name, mime) in seen:
            raise ValueError('media codec allowlist')
        seen.add((name, mime))
    drm = snapshot['drm']
    shape(drm, 'widevine,playready')
    widevine = drm['widevine']
    shape(widevine, 'state,supported,securityLevel')
    wv_state = text(widevine['state'], r'unobserved|ok|error')
    wv_support = text(widevine['supported'], r'unknown|yes|no')
    level = text(widevine['securityLevel'], r'unobserved|not_supported|L1|L2|L3|unknown')
    valid_widevine = ((wv_state == 'unobserved' and wv_support == 'unknown' and level == 'unobserved')
                     or (wv_state == 'error' and wv_support in {'unknown', 'yes'} and level == 'unknown')
                     or (wv_state == 'ok' and ((wv_support == 'no' and level == 'not_supported')
                                              or (wv_support == 'yes' and level in {'L1', 'L2', 'L3'}))))
    if not valid_widevine:
        raise ValueError('media Widevine state')
    playready = drm['playready']
    shape(playready, 'state,supported')
    pr_state = text(playready['state'], r'unobserved|ok|error')
    pr_support = text(playready['supported'], r'unknown|yes|no')
    if not ((pr_state == 'ok' and pr_support in {'yes', 'no'})
            or (pr_state in {'unobserved', 'error'} and pr_support == 'unknown')):
        raise ValueError('media PlayReady state')
    states = (env_state, package_state, codec_state, wv_state, pr_state)
    complete = all(state == 'ok' for state in states)
    if status == 'error':
        if reason not in {'media_preflight', 'media_helper_unavailable', 'media_attempt_interrupted'} or any(
                state != 'unobserved' for state in states):
            raise ValueError('media failure state')
    elif complete != (status == 'ok') or reason != ('media_observed' if complete else 'media_partial'):
        raise ValueError('media completeness')
    if len(encoded(snapshot)) > MAX_MEDIA_CAPABILITIES_SNAPSHOT or len(encoded(data)) > MAX_MEDIA_CAPABILITIES_REPORT:
        raise ValueError('media report size')
    return data


def validate_boot_readiness_report(data):
    if not isinstance(data, dict) or type(data.get('schema')) is not int or data['schema'] not in {1, 2}:
        raise ValueError('snapshot envelope')
    keys = {'schema', 'package', 'versionCode', 'snapshot'}
    if data['schema'] == 2:
        keys.add('provenance')
    if set(data) != keys:
        raise ValueError('snapshot envelope')
    if data['package'] != PACKAGE:
        raise ValueError('snapshot schema')
    if type(data['versionCode']) is not int or (data['schema'], data['versionCode']) not in {(1, 54), (2, 55)}:
        raise ValueError('snapshot version')
    if data['schema'] == 2:
        validate_collection_provenance(data['provenance'])
    snapshot = data['snapshot']
    if not isinstance(snapshot, dict) or set(snapshot) != {'schema', 'status', 'reason', 'files'}:
        raise ValueError('snapshot shape')
    if type(snapshot['schema']) is not int or snapshot['schema'] != 1:
        raise ValueError('snapshot schema')
    reasons = {'snapshot_observed': 'ok', 'snapshot_partial': 'partial',
               'snapshot_preflight': 'error', 'snapshot_helper_unavailable': 'error',
               'snapshot_attempt_interrupted': 'error'}
    if not isinstance(snapshot['reason'], str) or reasons.get(snapshot['reason']) != snapshot['status']:
        raise ValueError('snapshot reason')
    files = snapshot['files']
    if not isinstance(files, dict) or set(files) != {'iomem', 'cmdline', 'partitions', 'mtd', 'mounts'}:
        raise ValueError('snapshot files')
    block = r'(?:mmcblk[0-9]{1,2}(?:p[1-9][0-9]{0,2}|boot[01]|rpmb)?|mtdblock[0-9]{1,3})'
    number = r'(?:0[xX][0-9a-fA-F]{1,8}|[0-9]{1,10})'
    size = number + r'[kKmMgG]?'
    cmdline = {'bootid': '[12]', 'mem': size + '(?:@' + number + ')?', 'vmalloc': size,
               'initrd': number + ',' + number,
               'root': r'/dev/(?:ram[0-9]{1,2}|block/' + block + ')',
               'rootfstype': r'ext4|ext3|ext2|ramfs|rootfs|squashfs',
               'console': r'(?:tty(?:AMA|S)?[0-9]{1,3}|hvc[0-9]{1,3})(?:,(?:9600|19200|38400|57600|115200)(?:n8)?)?'}
    iomem_label = (r'(?:System RAM|Kernel code|Kernel data|reserved|ath|uart-pl011|f9200000\.gpu|other|'
                   r'/soc/(?:amba/uart@0xf8b0[02]000|ehci@0xf9890000|ethernet@f9841000|'
                   r'himciv200\.(?:MMC@0xf9830000|SD@0xf9820000|SD@0xf9c40000)|'
                   r'ohci@0xf9880000|pcie@f9860000|xhci@0xf98[ab]0000))')
    mount_source = (r'(?:rootfs|/dev/block/' + block + r'|/dev/block/platform/(?:soc|hi_mci\.0)/by-name/'
                    r'(?:system|userdata|cache|persist|vendor|securestore|tmpdata))')
    mtd_label = r'(?:fastboot|bootargs|boot|kernel|recovery|system|userdata|cache|rootfs|misc|baseparam|other)'
    total = 0
    for name, row in files.items():
        if not isinstance(row, dict) or set(row) != {'status', 'text', 'bytes'}:
            raise ValueError('snapshot row')
        if not isinstance(row['status'], str) or row['status'] not in {
                'unobserved', 'ok', 'absent', 'unreadable', 'error', 'truncated', 'malformed', 'limit'}:
            raise ValueError('snapshot row status')
        bounded_integer(row['bytes'], 0, 16384)
        text = row['text']
        if not isinstance(text, str) or re.fullmatch(r'[\x20-\x7e\n]*', text) is None:
            raise ValueError('snapshot text')
        if row['bytes'] != len(text) or (row['status'] != 'ok' and text):
            raise ValueError('snapshot byte count')
        total += row['bytes']
        if text and not text.endswith('\n'):
            raise ValueError('snapshot incomplete line')
        lines = text.splitlines()
        if name == 'cmdline':
            if text and (len(lines) != 1 or not lines[0] or '  ' in lines[0]
                         or lines[0].startswith(' ') or lines[0].endswith(' ')):
                raise ValueError('snapshot cmdline spacing')
            lines = lines[0].split(' ') if lines else []
        if len(lines) > (256 if name in {'partitions', 'mounts'} else 128):
            raise ValueError('snapshot line count')
        seen = set()
        for line in lines:
            if name == 'cmdline':
                key, separator, value = line.partition('=')
                if not separator or key not in cmdline or key in seen or re.fullmatch(cmdline[key], value) is None:
                    raise ValueError('snapshot cmdline')
                seen.add(key)
            elif name == 'iomem':
                match = re.fullmatch(r'([0-9a-f]{8})-([0-9a-f]{8}) : ' + iomem_label, line)
                if match is None or int(match[1], 16) > int(match[2], 16):
                    raise ValueError('snapshot iomem')
            elif name == 'partitions':
                match = re.fullmatch(r'(0|[1-9][0-9]{0,3}) (0|[1-9][0-9]{0,6}) (0|[1-9][0-9]{0,12}) (' + block + ')', line)
                if (match is None or int(match[1]) > 4095 or int(match[2]) > 1048575
                        or int(match[3]) > 1099511627776 or match[4] in seen):
                    raise ValueError('snapshot partitions')
                seen.add(match[4])
            elif name == 'mtd':
                match = re.fullmatch(r'(mtd[0-9]{1,3}): [0-9a-f]{8} [0-9a-f]{8} "' + mtd_label + '"', line)
                if match is None or match[1] in seen:
                    raise ValueError('snapshot mtd')
                seen.add(match[1])
            else:
                match = re.fullmatch(mount_source + r' (/|/system|/data|/cache|/persist|/vendor|/securestore|/mnt/ddd) '
                                     r'(?:rootfs|ext4|ext3|ext2|squashfs) (?:ro|rw) 0 0', line)
                if match is None or match[1] in seen:
                    raise ValueError('snapshot mounts')
                seen.add(match[1])
        if snapshot['status'] == 'error' and row['status'] != 'unobserved':
            raise ValueError('snapshot fallback')
    complete = all(row['status'] == 'ok' for row in files.values())
    if (snapshot['status'] == 'ok') != complete or total > 16384:
        raise ValueError('snapshot completeness')
    if len(encoded(snapshot)) > 24576 or len(encoded(data)) > MAX_BOOT_READINESS_REPORT:
        raise ValueError('snapshot size')
    return data


def verify_apk(path):
    badging = command([TOOLS / 'aapt', 'dump', 'badging', path]).decode('utf-8')
    package = re.findall(r"^package: name='([^']+)' versionCode='([0-9]+)'", badging, re.M)
    if len(package) != 1 or package[0][0] != PACKAGE:
        raise ValueError('APK package')
    version = int(package[0][1])
    sdk = re.findall(r"^sdkVersion:'([0-9]+)'$", badging, re.M)
    maximum = re.findall(r"^maxSdkVersion:'([0-9]+)'$", badging, re.M)
    if (not 1 <= version <= 2147483647 or len(sdk) != 1 or not 1 <= int(sdk[0]) <= 22
            or len(maximum) > 1 or (maximum and int(maximum[0]) < 22)):
        raise ValueError('APK version or minimum SDK')
    signed = command([JAVA, '-jar', TOOLS / 'apksigner.jar', 'verify', '--verbose', '--print-certs',
                      '--min-sdk-version', '22', '--max-sdk-version', '22', path])
    certificates = re.findall(rb'^Signer #\d+ certificate SHA-256 digest: ([0-9a-fA-F]{64})\s*$', signed, re.M)
    expected = PLATFORM_SIGNER if version >= PLATFORM_FIRST_VERSION else LEGACY_SIGNER
    if certificates != [expected.encode('ascii')] or b'Verified using v1 scheme (JAR signing): true' not in signed:
        raise ValueError('APK signer or Android 22 verification')
    return version


def input_apk(path):
    path = Path(path).absolute()
    parent = BASE.directory_fd(path.parent)
    descriptor = None
    try:
        descriptor = os.open(path.name, os.O_RDONLY | NOFOLLOW, dir_fd=parent)
        before = os.fstat(descriptor)
        if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.getuid() or before.st_nlink != 1
                or stat.S_IMODE(before.st_mode) & 0o022 or not 4 <= before.st_size <= MAX_APK):
            raise ValueError('owned APK required')
        with os.fdopen(descriptor, 'rb') as stream:
            descriptor = None
            raw = stream.read(MAX_APK + 1)
            after = os.fstat(stream.fileno())
        if len(raw) != before.st_size or before.st_mtime_ns != after.st_mtime_ns or not raw.startswith(b'PK\x03\x04'):
            raise ValueError('APK changed or invalid')
        return raw
    finally:
        if descriptor is not None:
            os.close(descriptor)
        os.close(parent)


def b64(raw):
    return base64.b64encode(raw).decode('ascii')


def unb64(value, maximum):
    if not isinstance(value, str) or len(value) > 4 * ((maximum + 2) // 3):
        raise ValueError('base64 size')
    raw = base64.b64decode(value.encode('ascii'), validate=True)
    if len(raw) > maximum or b64(raw) != value:
        raise ValueError('base64 encoding')
    return raw


class MaintenanceStore:
    def __init__(self, runtime):
        self.runtime = Path(runtime).absolute()
        self.root = self.artifacts = self.releases = None
        self.lock = threading.Lock()
        self.errors = 0
        try:
            self.root = BASE.directory_fd(self.runtime, private=True)
            key_pair(self.root)
            self._ha_return_token = ensure_ha_return_config(self.root)['token']
            self.artifacts = BASE.private_child(self.root, 'artifacts')
            self.releases = BASE.private_child(self.root, 'releases')
        except Exception:
            self.close()
            raise

    def close(self):
        for name in ('artifacts', 'releases', 'root'):
            descriptor = getattr(self, name)
            if descriptor is not None:
                os.close(descriptor)
                setattr(self, name, None)

    def error(self):
        with self.lock:
            self.errors += 1

    def _parse_envelope(self, raw):
        envelope = BASE.strict_json(raw)
        if not isinstance(envelope, dict) or set(envelope) != {'payload', 'signature'}:
            raise ValueError('release envelope')
        payload = unb64(envelope['payload'], 4096)
        signature = unb64(envelope['signature'], 1024)
        data = validate_payload(BASE.strict_json(payload))
        return envelope, payload, signature, data

    def _verify_signature(self, payload, signature):
        temporary = '.verify-' + secrets.token_hex(16)
        write_file(self.root, temporary, signature)
        key_fd = signature_fd = None
        try:
            key_fd = os.open('public.der', os.O_RDONLY | NOFOLLOW, dir_fd=self.root)
            BASE.private_file_info(key_fd)
            signature_fd = os.open(temporary, os.O_RDONLY | NOFOLLOW, dir_fd=self.root)
            command([OPENSSL, 'dgst', '-sha256', '-verify', '/dev/fd/' + str(key_fd), '-keyform', 'DER',
                     '-signature', '/dev/fd/' + str(signature_fd)], payload, (key_fd, signature_fd))
        finally:
            for descriptor in (key_fd, signature_fd):
                if descriptor is not None:
                    os.close(descriptor)
            os.unlink(temporary, dir_fd=self.root)

    def verify_envelope(self, raw):
        envelope, payload, signature, data = self._parse_envelope(raw)
        self._verify_signature(payload, signature)
        return envelope, data

    def current(self):
        try:
            raw = read_private(self.root, 'current.json', MAX_RELEASE)
        except FileNotFoundError:
            return None
        return self.verify_envelope(raw)

    def release(self):
        try:
            raw = read_private(self.root, 'current.json', MAX_RELEASE)
        except FileNotFoundError:
            return None
        envelope, payload, signature, data = self._parse_envelope(raw)
        if data['expiresAt'] <= int(time.time()):
            return None
        self._verify_signature(payload, signature)
        apk = self.apk(data['sha256'])
        if len(apk) != data['size']:
            raise ValueError('release artifact size')
        return envelope

    def apk(self, checksum):
        if not isinstance(checksum, str) or re.fullmatch(DIGEST, checksum) is None:
            raise ValueError('artifact hash')
        raw = read_private(self.artifacts, checksum + '.apk', MAX_APK)
        if not 4 <= len(raw) <= MAX_APK or hashlib.sha256(raw).hexdigest() != checksum:
            raise ValueError('artifact integrity')
        return raw

    def report(self, data):
        data = validate_report(data)
        value = {'receivedAt': int(time.time()), 'report': data}
        with self.lock:
            write_file(self.root, 'latest-report.json', encoded(value), replace=True)

    def home_report(self, data):
        value = {'receivedAt': int(time.time()), 'report': validate_home_report(data)}
        with self.lock:
            write_file(self.root, 'latest-home-report.json', encoded(value), replace=True)

    def startup_report(self, data):
        value = {'receivedAt': int(time.time()), 'report': validate_startup_report(data)}
        with self.lock:
            write_file(self.root, 'latest-startup-report.json', encoded(value), replace=True)

    def crash_report(self, data):
        value = {'receivedAt': int(time.time()), 'report': validate_crash_report(data)}
        with self.lock:
            write_file(self.root, 'latest-crash-report.json', encoded(value), replace=True)

    def uart_report(self, data):
        value = {'receivedAt': int(time.time()), 'report': validate_uart_report(data)}
        with self.lock:
            write_file(self.root, 'latest-uart-report.json', encoded(value), replace=True)

    def console_report(self, data):
        value = {'receivedAt': int(time.time()), 'report': validate_console_report(data)}
        with self.lock:
            write_file(self.root, 'latest-console-report.json', encoded(value), replace=True)

    def boot_readiness_report(self, data):
        self._collection_report(data, media=False)

    def media_capabilities_report(self, data):
        self._collection_report(data, media=True)

    def _collection_report(self, data, *, media):
        validator = validate_media_capabilities_report if media else validate_boot_readiness_report
        data = validator(data)
        now = int(time.time())
        bounded_integer(now, 0, 9223372036854775807)
        latest_name = 'latest-media-capabilities-report.json' if media else 'latest-boot-readiness-report.json'
        history_name = 'media-capabilities-report-history.json' if media else 'boot-readiness-report-history.json'
        history_maximum = MAX_MEDIA_CAPABILITIES_HISTORY if media else MAX_BOOT_READINESS_HISTORY
        report_maximum = MAX_MEDIA_CAPABILITIES_REPORT if media else MAX_BOOT_READINESS_REPORT
        history_limit = MEDIA_CAPABILITIES_HISTORY_LIMIT if media else BOOT_READINESS_HISTORY_LIMIT
        history_key = r'v56:[0-9a-f]{32}' if media else r'(?:v54:[0-9a-f]{64}|v55:[0-9a-f]{32})'

        def identity(report):
            digest = hashlib.sha256(encoded(report)).hexdigest()
            if media:
                key = 'v56:' + report['provenance']['collectionId']
            else:
                key = ('v55:' + report['provenance']['collectionId']) if report['schema'] == 2 else ('v54:' + digest)
            return key, digest

        with self.lock:
            try:
                history = BASE.strict_json(read_private(self.root, history_name, history_maximum))
            except FileNotFoundError:
                history = {'schema': 1, 'collections': []}
            if (not isinstance(history, dict) or set(history) != {'schema', 'collections'}
                    or type(history['schema']) is not int or history['schema'] != 1
                    or not isinstance(history['collections'], list)
                    or len(history['collections']) > history_limit):
                raise ValueError('snapshot history')
            records = {}
            for entry in history['collections']:
                if not isinstance(entry, dict) or set(entry) != {'key', 'sha256', 'receivedAt', 'lastReceivedAt'}:
                    raise ValueError('snapshot history entry')
                if (not isinstance(entry['key'], str)
                        or re.fullmatch(history_key, entry['key']) is None
                        or not isinstance(entry['sha256'], str) or re.fullmatch(DIGEST, entry['sha256']) is None
                        or entry['key'] in records):
                    raise ValueError('snapshot history identity')
                bounded_integer(entry['receivedAt'], 0, 9223372036854775807)
                bounded_integer(entry['lastReceivedAt'], entry['receivedAt'], 9223372036854775807)
                if entry['key'].startswith('v54:') and entry['key'][4:] != entry['sha256']:
                    raise ValueError('snapshot legacy identity')
                records[entry['key']] = entry

            def remember(report, first, last):
                key, digest = identity(report)
                if key in records:
                    entry = records[key]
                    if entry['sha256'] != digest:
                        raise ValueError('snapshot collection conflict')
                    entry['lastReceivedAt'] = max(entry['lastReceivedAt'], last)
                else:
                    while len(records) >= history_limit:
                        evicted = history['collections'].pop(0)
                        records.pop(evicted['key'], None)
                    entry = {'key': key, 'sha256': digest, 'receivedAt': first, 'lastReceivedAt': last}
                    history['collections'].append(entry)
                    records[key] = entry
                return entry

            try:
                previous = BASE.strict_json(read_private(self.root, latest_name, report_maximum))
            except FileNotFoundError:
                previous = None
            if previous is not None:
                if not isinstance(previous, dict) or set(previous) not in (
                        {'receivedAt', 'report'}, {'receivedAt', 'lastReceivedAt', 'freshness', 'report'}):
                    raise ValueError('snapshot stored report')
                bounded_integer(previous['receivedAt'], 0, 9223372036854775807)
                last = previous.get('lastReceivedAt', previous['receivedAt'])
                bounded_integer(last, previous['receivedAt'], 9223372036854775807)
                remember(validator(previous['report']), previous['receivedAt'], last)
            entry = remember(data, now, now)
            value = {'receivedAt': entry['receivedAt'], 'lastReceivedAt': entry['lastReceivedAt'],
                     'freshness': {'state': 'unknown', 'bootContinuity': 'unverified',
                                   'collectionTime': 'reported_attempt_start' if media or data['schema'] == 2 else 'unavailable'},
                     'report': data}
            raw_history = encoded(history)
            if len(raw_history) > history_maximum:
                raise ValueError('snapshot history size')
            write_file(self.root, history_name, raw_history, replace=True)
            write_file(self.root, latest_name, encoded(value), replace=True)

    def factory_overlay_report(self, data):
        value = {'receivedAt': int(time.time()), 'report': validate_factory_overlay_report(data)}
        latest = 'latest-factory-overlay-report.json'
        history_file = 'factory-overlay-report-history.json'
        with self.lock:
            try:
                read_private(self.root, latest, MAX_REPORT)
            except FileNotFoundError:
                pass
            try:
                history = BASE.strict_json(read_private(self.root, history_file, MAX_REPORT))
            except FileNotFoundError:
                history = {'schema': 1, 'reports': []}
            if (not isinstance(history, dict) or set(history) != {'schema', 'reports'}
                    or type(history['schema']) is not int or history['schema'] != 1
                    or not isinstance(history['reports'], list)
                    or len(history['reports']) > FACTORY_OVERLAY_HISTORY_LIMIT):
                raise ValueError('factory overlay history shape')
            for entry in history['reports']:
                if not isinstance(entry, dict) or set(entry) != {'receivedAt', 'report'}:
                    raise ValueError('factory overlay history entry')
                bounded_integer(entry['receivedAt'], 0, 9223372036854775807)
                validate_factory_overlay_report(entry['report'])
            history['reports'] = (history['reports'] + [value])[-FACTORY_OVERLAY_HISTORY_LIMIT:]
            raw_history = encoded(history)
            if len(raw_history) > MAX_REPORT:
                raise ValueError('factory overlay history size')
            write_file(self.root, history_file, raw_history, replace=True)
            write_file(self.root, latest, encoded(value), replace=True)

    def ha_return_token(self):
        return self._ha_return_token

    def request_return_home(self, source='web', command=None):
        if not isinstance(source, str) or source not in RETURN_HOME_SOURCES:
            raise ValueError('return home source')
        if command is not None and not matches_voice_return_command(command):
            raise ValueError('return voice command mismatch')
        now = int(time.time())
        record = validate_return_home_record({
            'schema': 1,
            'action': 'return_home',
            'id': secrets.token_hex(16),
            'source': source,
            'requestedAt': now,
            'expiresAt': now + RETURN_HOME_TTL,
        })
        with self.lock:
            write_file(self.root, 'return-home.json', encoded(record), replace=True)
        return {'ok': True, 'request': record}

    def pending_return_home(self):
        try:
            raw = read_private(self.root, 'return-home.json', MAX_RETURN_HOME)
        except FileNotFoundError:
            return None
        record = validate_return_home_record(BASE.strict_json(raw))
        if record['expiresAt'] <= int(time.time()):
            return None
        return record

    def acknowledge_return_home(self, request_id):
        if not isinstance(request_id, str) or re.fullmatch(IDENTIFIER, request_id) is None:
            raise ValueError('return ack id')
        with self.lock:
            try:
                raw = read_private(self.root, 'return-home.json', MAX_RETURN_HOME)
            except FileNotFoundError:
                return {'ok': True, 'cleared': False}
            record = validate_return_home_record(BASE.strict_json(raw))
            matched = record['id'] == request_id
            if matched or record['expiresAt'] <= int(time.time()):
                try:
                    os.unlink('return-home.json', dir_fd=self.root)
                    os.fsync(self.root)
                except FileNotFoundError:
                    pass
                return {'ok': True, 'cleared': matched}
            return {'ok': True, 'cleared': False}

    def status(self):
        report = None
        try:
            saved = BASE.strict_json(read_private(self.root, 'latest-report.json', MAX_REPORT))
            if set(saved) != {'receivedAt', 'report'} or type(saved['receivedAt']) is not int:
                raise ValueError('stored report')
            report = {'receivedAt': saved['receivedAt'], 'report': validate_report(saved['report'])}
        except FileNotFoundError:
            pass
        envelope = self.release()
        release = BASE.strict_json(unb64(envelope['payload'], 4096)) if envelope else None
        return {'ok': True, 'release': release, 'latestReport': report, 'errors': self.errors}

    def publish(self, source):
        descriptor = os.open('.publish.lock', os.O_RDWR | os.O_CREAT | NOFOLLOW, 0o600, dir_fd=self.root)
        try:
            BASE.private_file_info(descriptor)
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return self.publish_locked(source)
        finally:
            os.close(descriptor)

    def withdraw(self):
        descriptor = os.open('.publish.lock', os.O_RDWR | os.O_CREAT | NOFOLLOW, 0o600, dir_fd=self.root)
        try:
            BASE.private_file_info(descriptor)
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            current = self.current()
            if current is None:
                return {'ok': True, 'withdrawn': False}
            os.unlink('current.json', dir_fd=self.root)
            os.fsync(self.root)
            return {'ok': True, 'withdrawn': True, 'releaseId': current[1]['id']}
        finally:
            os.close(descriptor)

    def publish_locked(self, source):
        raw = input_apk(source)
        info = os.fstatvfs(self.root)
        if info.f_bavail * info.f_frsize < len(raw) + 16 * 1024 * 1024:
            raise ValueError('insufficient disk space')
        staging = '.apk-' + secrets.token_hex(16)
        write_file(self.root, staging, raw)
        try:
            version = verify_apk(self.runtime / staging)
            if version < PLATFORM_FIRST_VERSION:
                raise ValueError('legacy release publication disabled')
            if read_private(self.root, staging, MAX_APK) != raw:
                raise ValueError('staged APK changed')
            previous = self.current()
            if previous is not None:
                _, previous_data = previous
                if version <= previous_data['versionCode']:
                    raise ValueError('release version must increase')
            checksum = hashlib.sha256(raw).hexdigest()
            payload = encoded(validate_payload({'schema': 1, 'action': 'update', 'id': secrets.token_hex(16),
                      'package': PACKAGE, 'versionCode': version, 'size': len(raw), 'sha256': checksum,
                      'expiresAt': int(time.time()) + 86400}))
            descriptor = os.open('signing.pem', os.O_RDONLY | NOFOLLOW, dir_fd=self.root)
            try:
                BASE.private_file_info(descriptor)
                signature = command([OPENSSL, 'dgst', '-sha256', '-sign', '/dev/fd/' + str(descriptor)],
                                    payload, (descriptor,))
            finally:
                os.close(descriptor)
            envelope = encoded({'payload': b64(payload), 'signature': b64(signature)})
            _, data = self.verify_envelope(envelope)
            write_file(self.artifacts, checksum + '.apk', raw)
            write_file(self.releases, data['id'] + '.json', envelope)
            write_file(self.root, 'current.json', envelope, replace=True)
            return {'ok': True, 'release': data}
        finally:
            os.unlink(staging, dir_fd=self.root)


class MaintenanceHandler(BASE.ReceiverHandler):
    server_version = 'PanelMaintenance'

    def authorized(self):
        value = self.single_header('Authorization')
        return (self.trusted_request(self.server.config['device']) and value is not None and value.isascii()
                and secrets.compare_digest(value, 'Bearer ' + self.server.config['token']))

    def local_authorized(self):
        return any(self.trusted_request(address) for address in (self.server.config['host'], '127.0.0.1'))

    def ha_authorized(self):
        value = self.single_header('Authorization')
        return (is_private_lan_or_loopback(self.client_address[0])
                and self.trusted_request(self.client_address[0])
                and value is not None and value.isascii()
                and secrets.compare_digest(value, 'Bearer ' + self.server.store.ha_return_token()))

    def bytes_reply(self, code, raw=b'', content_type='application/octet-stream'):
        self.close_connection = True
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.headers.get_all('Content-Length') not in (None, ['0']):
            return self.reject(400)
        try:
            if self.path == '/internal/status':
                if not self.local_authorized():
                    return self.reject(403)
                return self.reply(200, self.server.store.status())
            if not self.authorized():
                return self.reject(403)
            if self.path == '/v1/release':
                release = self.server.store.release()
                return self.reply(200, release) if release else self.bytes_reply(204)
            if self.path == '/v1/return-home':
                pending = self.server.store.pending_return_home()
                return self.reply(200, pending) if pending else self.bytes_reply(204)
            match = re.fullmatch(r'/v1/apk/(' + DIGEST + ')', self.path)
            if match:
                return self.bytes_reply(200, self.server.store.apk(match[1]))
            self.reject(404)
        except FileNotFoundError:
            self.reject(404)
        except (ValueError, TypeError, UnicodeError, OSError, subprocess.SubprocessError):
            self.reject(400)

    def read_json_body(self, maximum):
        remaining = self.body_length('application/json', maximum)
        chunks = []
        while remaining:
            raw = self.read_chunk(remaining)
            chunks.append(raw)
            remaining -= len(raw)
        raw = b''.join(chunks)
        if (self.server.config['token'].encode('ascii') in raw
                or self.server.store.ha_return_token().encode('ascii') in raw):
            raise ValueError('credential in report')
        return BASE.strict_json(raw)

    def do_POST(self):
        try:
            if self.path == '/internal/return-home':
                if not self.local_authorized():
                    return self.reject(403)
                source, command_text = validate_return_home_request(
                    self.read_json_body(MAX_RETURN_HOME), {'web', 'cli', 'voice'}, 'web')
                created = self.server.store.request_return_home(source, command_text)['request']
                return self.reply(200, {'ok': True, 'id': created['id'], 'expiresAt': created['expiresAt']})
            if self.path == '/v1/return-home':
                if not self.ha_authorized():
                    return self.reject(403)
                source, command_text = validate_return_home_request(
                    self.read_json_body(MAX_RETURN_HOME), {'ha', 'voice'}, 'ha')
                created = self.server.store.request_return_home(source, command_text)['request']
                return self.reply(200, {'ok': True, 'id': created['id'], 'expiresAt': created['expiresAt']})
            if not self.authorized():
                return self.reject(403)
            if self.path not in {'/v1/report', '/v1/home-report', '/v1/startup-report', '/v1/crash-report',
                                 '/v1/uart-report', '/v1/factory-overlay-report', '/v1/console-report',
                                 '/v1/boot-readiness-report', '/v1/media-capabilities-report',
                                 '/v1/return-home/ack'}:
                return self.reject(404)
            maximum = {'/v1/report': MAX_REPORT, '/v1/home-report': MAX_HOME_REPORT,
                       '/v1/startup-report': MAX_STARTUP_REPORT, '/v1/crash-report': MAX_CRASH_REPORT,
                       '/v1/uart-report': MAX_UART_REPORT,
                       '/v1/factory-overlay-report': MAX_FACTORY_OVERLAY_REPORT,
                       '/v1/console-report': MAX_CONSOLE_REPORT,
                       '/v1/boot-readiness-report': MAX_BOOT_READINESS_REPORT,
                       '/v1/media-capabilities-report': MAX_MEDIA_CAPABILITIES_REPORT,
                       '/v1/return-home/ack': MAX_RETURN_HOME}[self.path]
            payload = self.read_json_body(maximum)
            if self.path == '/v1/home-report':
                self.server.store.home_report(payload)
            elif self.path == '/v1/startup-report':
                self.server.store.startup_report(payload)
            elif self.path == '/v1/crash-report':
                self.server.store.crash_report(payload)
            elif self.path == '/v1/uart-report':
                self.server.store.uart_report(payload)
            elif self.path == '/v1/factory-overlay-report':
                self.server.store.factory_overlay_report(payload)
            elif self.path == '/v1/console-report':
                self.server.store.console_report(payload)
            elif self.path == '/v1/boot-readiness-report':
                self.server.store.boot_readiness_report(payload)
            elif self.path == '/v1/media-capabilities-report':
                self.server.store.media_capabilities_report(payload)
            elif self.path == '/v1/return-home/ack':
                self.server.store.acknowledge_return_home(validate_return_home_ack(payload))
            else:
                self.server.store.report(payload)
            self.reply(200, {'ok': True})
        except BASE.RequestRejected as error:
            self.reject(error.status)
        except (TimeoutError, socket.timeout):
            self.reject(408)
        except (ValueError, TypeError, UnicodeError, OSError):
            self.reject(400)


class MaintenanceServer(BASE.ReceiverServer):
    def __init__(self, config, runtime, read_timeout=5, request_timeout=30):
        self.config = validate_config(config)
        self.authority = config['host'] + ':' + str(config['port'])
        self.read_timeout, self.request_timeout = read_timeout, request_timeout
        self.store = MaintenanceStore(runtime)
        self.stopping = threading.Event()
        self.workers = threading.BoundedSemaphore(4)
        self.connections = set()
        self.connection_lock = threading.Lock()
        try:
            ThreadingHTTPServer.__init__(self, (config['host'], config['port']), MaintenanceHandler)
        except Exception:
            self.store.close()
            raise


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--runtime', type=BASE.runtime_path, default=RUNTIME)
    commands = parser.add_subparsers(dest='action', required=True)
    init = commands.add_parser('init')
    init.add_argument('--backup-config', type=Path, default=BACKUP_CONFIG)
    serve = commands.add_parser('serve')
    serve.add_argument('--lifetime', type=int, default=86400)
    publish = commands.add_parser('publish')
    publish.add_argument('apk', type=Path)
    commands.add_parser('status')
    commands.add_parser('withdraw')
    return_home = commands.add_parser('return-home')
    return_home.add_argument('--command')
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        if args.action == 'init':
            print(json.dumps(initialize(args.runtime, args.backup_config)))
            return 0
        config = load_config(args.runtime)
        if args.action in {'publish', 'status', 'withdraw', 'return-home'}:
            store = MaintenanceStore(args.runtime)
            try:
                if args.action == 'publish':
                    result = store.publish(args.apk)
                elif args.action == 'withdraw':
                    result = store.withdraw()
                elif args.action == 'return-home':
                    source = 'voice' if args.command is not None else 'cli'
                    result = store.request_return_home(source, args.command)
                else:
                    result = store.status()
                print(json.dumps(result))
            finally:
                store.close()
            return 0
        if type(args.lifetime) is not int or not 0 <= args.lifetime <= MAX_SERVER_LIFETIME:
            raise ValueError('server lifetime')
        server = MaintenanceServer(config, args.runtime)
    except (ValueError, TypeError, OSError, subprocess.SubprocessError):
        print('Panel maintenance operation failed; check private files and verification tools.', file=sys.stderr)
        return 1
    timer = None
    if args.lifetime > 0:
        timer = threading.Timer(args.lifetime, server.stop)
        timer.daemon = True
        timer.start()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: threading.Thread(target=server.stop, daemon=True).start())
    print('Panel maintenance server ready.', flush=True)
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        if timer is not None:
            timer.cancel()
        server.server_close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
