import base64
import contextlib
import copy
import hashlib
import http.client
import importlib.util
import json
import os
from pathlib import Path
import socket
import stat
import tempfile
import threading
import time
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('maintenance', ROOT / 'hardware/panel_maintenance_server.py')
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)
CONFIG = {'version': 1, 'host': '192.0.2.10', 'device': '192.0.2.20',
          'port': 4186, 'token': 'a' * 64}


def report(**changes):
    value = {'schema': 1, 'versionCode': 30, 'package': M.PACKAGE, 'status': 'installed',
             'reason': 'install_complete', 'releaseId': 'b' * 32, 'home': 'panel', 'rootStatus': 'ok'}
    value.update(changes)
    return value


def home_report(**changes):
    value = {'schema': 1, 'package': M.PACKAGE, 'versionCode': 33,
             'home': {'resolved': 'com.kt.gigagenie.launcher/.ui.GreetingActivity', 'greetingEnabled': 0,
                      'candidates': ['dev.mimi.homepanel/net.quber.afactorymode.AFactoryModeMainActivity'],
                      'preferences': [{'component': 'com.kt.gigagenie.launcher/.ui.GreetingActivity',
                                       'filter': '<filter>\n\t<action name="android.intent.action.MAIN" />\n</filter>'}]}}
    value.update(changes)
    return value


def startup_report(**changes):
    value = {'schema': 1, 'package': M.PACKAGE, 'versionCode': 36,
             'currentPrefs': {'enabled': True, 'homeAttempted': True, 'homeConfigurationVersion': 2,
                              'status': 'idle', 'reason': 'no_release'},
             'startup': {'uptimeMs': 5000, 'bootId': 'unknown',
                         'properties': {name: 'unknown' for name in M.STARTUP_PROPERTIES},
                         'packages': [{'name': name, 'installed': False, 'versionCode': -1,
                                       'firstInstallTime': -1, 'lastUpdateTime': -1,
                                       'enabledState': -1, 'sourceDir': 'unknown'}
                                      for name in sorted(M.STARTUP_PACKAGES)],
                         'components': [{'name': name, 'state': -1} for name in sorted(M.STARTUP_COMPONENTS)],
                         'topActivities': [], 'factoryMarker': {'exists': False, 'uid': -1, 'mode': -1, 'size': -1},
                         'serviceComponents': [], 'error': 'unknown'}}
    value.update(changes)
    return value


def crash_report(**changes):
    value = {'schema': 1, 'package': M.PACKAGE, 'versionCode': 37,
             'crash': {'entries': [{'timeMs': 1794516058000, 'package': M.PACKAGE, 'tag': 'data_app_crash',
                                   'exception': 'java.lang.RuntimeException',
                                   'frames': [{'className': 'android.webkit.WebViewFactory',
                                               'methodName': 'getProvider', 'fileName': 'WebViewFactory.java',
                                               'lineNumber': 100}]}], 'error': 'none'}}
    value.update(changes)
    return value


def uart_report(**changes):
    value = {'schema': 1, 'package': M.PACKAGE, 'versionCode': 50,
             'result': {'status': 'ok', 'reason': 'uart_roundtrip_confirmed',
                        'uart': {'schema': 1, 'nonce': '0123456789abcdef', 'consoleState': 'stopped',
                                 'deviceVerified': True, 'readyWritten': True, 'matched': True,
                                 'ackWritten': True, 'termiosChanged': True, 'termiosRestored': True,
                                 'maximumMs': 25000, 'nativeSha256': 'b' * 64,
                                 'receivedBytes': 35, 'receivedLines': 1}}}
    value.update(changes)
    return value


def factory_overlay_report(**changes):
    value = {'schema': 1, 'package': M.PACKAGE, 'versionCode': 51,
             'result': {'status': 'ok', 'reason': 'overlay_dismissed',
                        'overlay': {'schema': 1, 'bdinfoState': 'present_deviceid', 'factoryFlagState': 'absent',
                                    'windowCount': 3, 'matchingWindowCount': 1, 'pid': 42,
                                    'windowVerified': True, 'processVerified': True, 'serviceStopRequested': True,
                                    'serviceStopped': True, 'signalSent': True, 'processGone': True, 'windowGone': True}}}
    value.update(changes)
    return value


def boot_readiness_report():
    texts = {'iomem': '00000000-3fffffff : System RAM\nffff2800-ffff4fff : other\n',
             'cmdline': 'mem=512M initrd=0x04000000,0x100000 bootid=2 console=ttyAMA0,115200\n',
             'partitions': '179 19 819200 mmcblk0p19\n179 22 4467712 mmcblk0p22\n',
             'mtd': '',
             'mounts': '/dev/block/mmcblk0p19 /system ext4 ro 0 0\n/dev/block/mmcblk0p7 /securestore ext4 rw 0 0\n/dev/block/mmcblk0p21 /mnt/ddd ext4 rw 0 0\n'}
    return {'schema': 1, 'package': M.PACKAGE, 'versionCode': 54,
            'snapshot': {'schema': 1, 'status': 'ok', 'reason': 'snapshot_observed',
                         'files': {key: {'status': 'ok', 'text': value, 'bytes': len(value)}
                                   for key, value in texts.items()}}}


def boot_readiness_v55_report(collection_id='b' * 32):
    value = boot_readiness_report()
    value.update(schema=2, versionCode=55, provenance={
        'collectionId': collection_id, 'collectedAtUnixMs': 1794576572000,
        'collectionUptimeMs': 12345, 'bootContinuity': 'unverified'})
    return value


def media_capabilities_report(collection_id='c' * 32):
    return {'schema': 1, 'package': M.PACKAGE, 'versionCode': 56,
            'provenance': {'collectionId': collection_id, 'collectedAtUnixMs': 1794576572000,
                           'collectionUptimeMs': 12345, 'bootContinuity': 'unverified'},
            'snapshot': {'schema': 1, 'status': 'ok', 'reason': 'media_observed', 'playbackVerified': False,
                         'environment': {'state': 'ok', 'api': 22, 'release': '5.1.1', 'model': 'CT1105_SB',
                                         'abis': ['armeabi-v7a', 'armeabi']},
                         'packages': {'state': 'ok', 'scope': 'visible_matching_packages', 'entries': [
                             {'name': 'com.netflix.bolt', 'versionCode': 20180107, 'versionName': '2018.1.7',
                              'enabled': True, 'launchIntent': False}]},
                         'codecs': {'state': 'ok', 'entries': [
                             {'name': 'OMX.hisi.video.decoder.avc', 'mime': 'video/avc'},
                             {'name': 'OMX.google.aac.decoder', 'mime': 'audio/mp4a-latm'}]},
                         'drm': {'widevine': {'state': 'ok', 'supported': 'yes', 'securityLevel': 'L3'},
                                 'playready': {'state': 'ok', 'supported': 'no'}}}}


def media_capabilities_failure(reason='media_attempt_interrupted'):
    value = media_capabilities_report()
    snapshot = value['snapshot']
    snapshot.update(status='error', reason=reason)
    snapshot['environment'] = {'state': 'unobserved', 'api': 0, 'release': '', 'model': '', 'abis': []}
    snapshot['packages'].update(state='unobserved', entries=[])
    snapshot['codecs'].update(state='unobserved', entries=[])
    snapshot['drm']['widevine'].update(state='unobserved', supported='unknown', securityLevel='unobserved')
    snapshot['drm']['playready'].update(state='unobserved', supported='unknown')
    return value


def console_report(**changes):
    value = {'schema': 1, 'package': M.PACKAGE, 'versionCode': 53,
             'console': {'schema': 1, 'status': 'ok', 'reason': 'console_observed',
                         'procConsoles': {'state': 'ok', 'entries': [
                             {'name': 'ttyAMA0', 'major': 204, 'minor': 64,
                              'enabled': True, 'preferred': True}]},
                         'active': {'state': 'ok', 'names': ['ttyAMA0']},
                         'bootConsole': {'state': 'empty', 'name': ''},
                         'service': {'state': 'absent'},
                         'nodes': {'console': {'state': 'character', 'major': 5, 'minor': 1, 'uid': 0, 'mode': 384},
                                   'uart': {'state': 'character', 'major': 204, 'minor': 64, 'uid': 0, 'mode': 384}}}}
    value.update(changes)
    return value


@contextlib.contextmanager
def running_server(runtime):
    original = M.ThreadingHTTPServer.server_bind

    def bind_local(server):
        server.server_address = ('127.0.0.1', 0)
        original(server)

    with mock.patch.object(M.ThreadingHTTPServer, 'server_bind', bind_local):
        server = M.MaintenanceServer(CONFIG, runtime, read_timeout=0.5, request_timeout=2)
    server.config['device'] = '127.0.0.1'
    worker = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
    worker.start()
    try:
        yield server
    finally:
        server.stop()
        worker.join(3)
        server.server_close()
        if worker.is_alive():
            raise AssertionError('server worker did not finish')


def request(server, method='GET', path='/v1/release', body=None, headers=None):
    connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
    values = {'Host': server.authority, 'Authorization': 'Bearer ' + CONFIG['token']}
    values.update(headers or {})
    try:
        connection.request(method, path, body=body, headers=values)
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        connection.close()


def raw_request(server, lines, body=b'', shutdown=False):
    connection = socket.create_connection(('127.0.0.1', server.server_port), timeout=3)
    try:
        connection.sendall(('\r\n'.join(lines) + '\r\n\r\n').encode('ascii') + body)
        if shutdown:
            connection.shutdown(socket.SHUT_WR)
        response = http.client.HTTPResponse(connection)
        response.begin()
        return response.status, response.read()
    finally:
        connection.close()


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='maintenance-tests-', dir=ROOT / 'runtime')
        self.base = Path(self.temporary.name)
        self.runtime = self.base / 'server'
        self.backup = self.base / 'backup.json'
        backup = dict(CONFIG, port=4185)
        self.backup.write_bytes(M.encoded(backup))
        self.backup.chmod(0o600)
        M.initialize(self.runtime, self.backup)

    def tearDown(self):
        self.temporary.cleanup()

    def store(self):
        value = M.MaintenanceStore(self.runtime)
        self.addCleanup(value.close)
        return value

    def apk(self, name='panel.apk'):
        path = self.base / name
        path.write_bytes(b'PK\x03\x04' + bytes(range(256)) * 7)
        path.chmod(0o600)
        return path

    def publish(self, store, version=40):
        with mock.patch.object(M, 'verify_apk', return_value=version):
            return store.publish(self.apk())

    def test_initialize_private_idempotent_and_fresh_credential(self):
        before = {name: (self.runtime / name).read_bytes() for name in ('config.json', 'signing.pem', 'public.der')}
        config = M.load_config(self.runtime)
        self.assertNotEqual(config['token'], CONFIG['token'])
        self.assertEqual(config['host'], CONFIG['host'])
        self.assertEqual(config['device'], CONFIG['device'])
        self.assertEqual(stat.S_IMODE(self.runtime.stat().st_mode), 0o700)
        self.assertFalse(M.initialize(self.runtime, self.backup)['created'])
        for name, raw in before.items():
            self.assertEqual((self.runtime / name).read_bytes(), raw)
            self.assertEqual(stat.S_IMODE((self.runtime / name).stat().st_mode), 0o600)

    def test_config_and_partial_initialization_fail_closed(self):
        for change in ({'port': 4185}, {'host': '127.0.0.1'}, {'host': '8.8.8.8'},
                       {'device': '169.254.1.1'}, {'device': CONFIG['host']}, {'version': True}, {'token': 'x'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                M.validate_config(dict(CONFIG, **change))
        (self.runtime / 'public.der').unlink()
        with self.assertRaises(ValueError):
            M.initialize(self.runtime, self.backup)

    def test_publish_real_rsa_signature_immutable_artifact_and_expiry(self):
        store = self.store()
        before = int(time.time())
        result = self.publish(store)
        envelope = store.release()
        payload = M.BASE.strict_json(base64.b64decode(envelope['payload']))
        self.assertEqual(payload, result['release'])
        self.assertEqual(set(payload), {'schema', 'action', 'id', 'package', 'versionCode', 'size', 'sha256', 'expiresAt'})
        self.assertEqual(payload['package'], 'dev.mimi.homepanel')
        self.assertEqual(payload['versionCode'], 40)
        self.assertTrue(before + 86400 <= payload['expiresAt'] <= int(time.time()) + 86400)
        self.assertEqual(len(base64.b64decode(envelope['signature'])), 256)
        self.assertEqual(store.apk(payload['sha256']), self.apk().read_bytes())
        for path in self.runtime.rglob('*'):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700 if path.is_dir() else 0o600)
            if path.is_file():
                self.assertEqual(path.stat().st_nlink, 1)
        with mock.patch.object(M.time, 'time', return_value=payload['expiresAt']):
            with mock.patch.object(M, 'write_file', side_effect=AssertionError('unexpected temp write')), \
                    mock.patch.object(M, 'command', side_effect=AssertionError('unexpected openssl spawn')):
                self.assertIsNone(store.release())
                self.assertIsNone(store.status()['release'])

    def test_signature_or_apk_tampering_rejected(self):
        store = self.store()
        release = self.publish(store)['release']
        envelope = store.release()
        changed = dict(release, versionCode=99)
        envelope['payload'] = M.b64(M.encoded(changed))
        with self.assertRaises(ValueError):
            store.verify_envelope(M.encoded(envelope))
        artifact = self.runtime / 'artifacts' / (release['sha256'] + '.apk')
        artifact.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            store.release()

    def test_versions_do_not_regress_even_after_expiry(self):
        store = self.store()
        release = self.publish(store, 41)['release']
        for version in (40, 41):
            with mock.patch.object(M.time, 'time', return_value=release['expiresAt'] + 1), \
                    mock.patch.object(M, 'verify_apk', return_value=version), self.assertRaises(ValueError):
                store.publish(self.apk())
        self.assertEqual(self.publish(store, 42)['release']['versionCode'], 42)

    def test_withdraw_does_not_allow_legacy_bridge_publication(self):
        store = self.store()
        self.publish(store, 40)
        self.assertTrue(store.withdraw()['withdrawn'])
        self.assertIsNone(store.current())
        preserved = {path.relative_to(self.runtime): path.read_bytes()
                     for directory in ('artifacts', 'releases')
                     for path in (self.runtime / directory).iterdir()}
        badge = b"package: name='dev.mimi.homepanel' versionCode='39' versionName='1.32'\nsdkVersion:'21'\n"
        signed = ('Verified using v1 scheme (JAR signing): true\nSigner #1 certificate SHA-256 digest: '
                  + M.LEGACY_SIGNER + '\n').encode('ascii')
        with mock.patch.object(M, 'command', side_effect=[badge, signed]) as invoke, \
                self.assertRaisesRegex(ValueError, 'legacy release publication disabled'):
            store.publish(self.apk())
        self.assertEqual(invoke.call_count, 2)
        self.assertIsNone(store.current())
        self.assertEqual({path.relative_to(self.runtime): path.read_bytes()
                          for directory in ('artifacts', 'releases')
                          for path in (self.runtime / directory).iterdir()}, preserved)
        self.assertFalse(any(path.name.startswith('.apk-') for path in self.runtime.iterdir()))

    def test_apk_verification_failure_publishes_nothing(self):
        store = self.store()
        with mock.patch.object(M, 'verify_apk', side_effect=ValueError('rejected')), self.assertRaises(ValueError):
            store.publish(self.apk())
        self.assertIsNone(store.release())
        self.assertEqual(list((self.runtime / 'artifacts').iterdir()), [])
        self.assertEqual(list((self.runtime / 'releases').iterdir()), [])
        self.assertFalse(any(path.name.startswith('.apk-') for path in self.runtime.iterdir()))

    def test_apksigner_pin_package_api_and_v1_required(self):
        signed = ('Verified using v1 scheme (JAR signing): true\nSigner #1 certificate SHA-256 digest: '
                  + M.LEGACY_SIGNER + '\n').encode('ascii')
        badge = b"package: name='dev.mimi.homepanel' versionCode='30' versionName='1.23'\nsdkVersion:'21'\n"
        with mock.patch.object(M, 'command', side_effect=[badge, signed]) as invoke:
            self.assertEqual(M.verify_apk(self.apk()), 30)
            self.assertEqual(invoke.call_args_list[0].args[0][1:3], ['dump', 'badging'])
            self.assertIn('--max-sdk-version', invoke.call_args_list[1].args[0])
        for bad in (signed.replace(M.LEGACY_SIGNER.encode(), b'0' * 64), signed.replace(b'true', b'false'),
                    signed + b'Signer #2 certificate SHA-256 digest: ' + M.LEGACY_SIGNER.encode() + b'\n'):
            with mock.patch.object(M, 'command', side_effect=[badge, bad]), self.assertRaises(ValueError):
                M.verify_apk(self.apk())
        for bad in (badge.replace(b'dev.mimi.homepanel', b'net.quber.afactorymode'),
                    badge.replace(b"sdkVersion:'21'", b"sdkVersion:'23'"),
                    badge.replace(b"versionCode='30'", b"versionCode='0'"),
                    badge + b"maxSdkVersion:'21'\n"):
            with mock.patch.object(M, 'command', return_value=bad) as invoke, self.assertRaises(ValueError):
                M.verify_apk(self.apk())
            self.assertEqual(invoke.call_count, 1)

    def test_apksigner_transition_requires_exact_version_signer(self):
        for version, expected in ((1, M.LEGACY_SIGNER), (39, M.LEGACY_SIGNER),
                                  (40, M.PLATFORM_SIGNER), (41, M.PLATFORM_SIGNER),
                                  (2147483647, M.PLATFORM_SIGNER)):
            badge = ("package: name='dev.mimi.homepanel' versionCode='%d' versionName='test'\n"
                     "sdkVersion:'21'\n" % version).encode('ascii')
            for signer in (M.LEGACY_SIGNER, M.PLATFORM_SIGNER, '0' * 64):
                signed = ('Verified using v1 scheme (JAR signing): true\n'
                          'Signer #1 certificate SHA-256 digest: ' + signer + '\n').encode('ascii')
                with self.subTest(version=version, signer=signer), \
                        mock.patch.object(M, 'command', side_effect=[badge, signed]):
                    if signer == expected:
                        self.assertEqual(M.verify_apk(self.apk()), version)
                    else:
                        with self.assertRaises(ValueError):
                            M.verify_apk(self.apk())
            signed = ('Verified using v1 scheme (JAR signing): true\n'
                      'Signer #1 certificate SHA-256 digest: ' + expected + '\n'
                      'Signer #2 certificate SHA-256 digest: ' + expected + '\n').encode('ascii')
            with self.subTest(version=version, multiple=True), \
                    mock.patch.object(M, 'command', side_effect=[badge, signed]), self.assertRaises(ValueError):
                M.verify_apk(self.apk())

    def test_transition_signer_mismatch_does_not_publish(self):
        store = self.store()
        existing = self.publish(store, 40)
        before = (self.runtime / 'current.json').read_bytes()
        artifacts = sorted(path.name for path in (self.runtime / 'artifacts').iterdir())
        releases = sorted(path.name for path in (self.runtime / 'releases').iterdir())
        badge = b"package: name='dev.mimi.homepanel' versionCode='41' versionName='test'\nsdkVersion:'21'\n"
        signed = ('Verified using v1 scheme (JAR signing): true\nSigner #1 certificate SHA-256 digest: '
                  + M.LEGACY_SIGNER + '\n').encode('ascii')
        with mock.patch.object(M, 'command', side_effect=[badge, signed]), self.assertRaises(ValueError):
            store.publish(self.apk())
        self.assertEqual((self.runtime / 'current.json').read_bytes(), before)
        self.assertEqual(sorted(path.name for path in (self.runtime / 'artifacts').iterdir()), artifacts)
        self.assertEqual(sorted(path.name for path in (self.runtime / 'releases').iterdir()), releases)
        self.assertEqual(store.release()['payload'], M.b64(M.encoded(existing['release'])))

    def test_input_and_storage_reject_links_permissions_and_size(self):
        apk = self.apk()
        symlink = self.base / 'link.apk'
        symlink.symlink_to(apk)
        with self.assertRaises(OSError):
            M.input_apk(symlink)
        linked_dir = self.base / 'directory-link'
        linked_dir.symlink_to(self.base, target_is_directory=True)
        with self.assertRaises(OSError):
            M.input_apk(linked_dir / apk.name)
        hardlink = self.base / 'hard.apk'
        os.link(apk, hardlink)
        with self.assertRaises(ValueError):
            M.input_apk(apk)
        hardlink.unlink()
        apk.chmod(0o620)
        with self.assertRaises(ValueError):
            M.input_apk(apk)
        apk.chmod(0o600)
        with apk.open('r+b') as stream:
            stream.truncate(M.MAX_APK + 1)
        with self.assertRaises(ValueError):
            M.input_apk(apk)
        config = self.runtime / 'config.json'
        config.chmod(0o644)
        with self.assertRaises(ValueError):
            M.load_config(self.runtime)

    def test_payload_and_report_shapes_are_exact_and_bounded(self):
        valid = {'schema': 1, 'action': 'update', 'id': 'a' * 32, 'package': M.PACKAGE,
                 'versionCode': 30, 'size': 4, 'sha256': 'a' * 64, 'expiresAt': 1800000000}
        self.assertEqual(M.validate_payload(valid), valid)
        for change in ({'schema': True}, {'action': 'command'}, {'package': 'net.quber.afactorymode'},
                       {'versionCode': True}, {'size': M.MAX_APK + 1}, {'sha256': '../apk'},
                       {'url': 'http://example.invalid/'}, {'expiresAt': '1800000000'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                M.validate_payload(dict(valid, **change))
        self.assertEqual(M.validate_report(report()), report())
        self.assertEqual(M.validate_report(report(package='net.quber.afactorymode', releaseId=''))['releaseId'], '')
        for change in ({'schema': True}, {'extra': 'ignored'}, {'reason': 'private data'}, {'reason': 'x' * 121},
                       {'releaseId': '/tmp/file'}, {'versionCode': 0}, {'status': 'exec'}, {'home': 'yes'},
                       {'package': 'other.app'}, {'rootStatus': []}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                M.validate_report(report(**change))

    def test_http_release_apk_report_and_internal_status(self):
        with running_server(self.runtime) as server:
            self.assertEqual(request(server)[0], 204)
            self.assertEqual(request(server)[2], b'')
            release = self.publish(server.store)['release']
            code, headers, raw = request(server)
            self.assertEqual(code, 200)
            self.assertEqual(headers['Cache-Control'], 'no-store')
            self.assertEqual(M.BASE.strict_json(base64.b64decode(json.loads(raw)['payload'])), release)
            code, _, raw = request(server, path='/v1/apk/' + release['sha256'])
            self.assertEqual(code, 200)
            self.assertEqual(hashlib.sha256(raw).hexdigest(), release['sha256'])
            code, _, raw = request(server, 'POST', '/v1/report', M.encoded(report()), {'Content-Type': 'application/json'})
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(raw), {'ok': True})
            code, _, raw = request(server, path='/internal/status', headers={'Authorization': 'not-needed'})
            self.assertEqual(code, 200)
            self.assertNotIn(CONFIG['token'].encode(), raw)
            self.assertNotIn(b'PRIVATE KEY', raw)
            self.assertEqual(json.loads(raw)['latestReport']['report'], report())
            self.assertEqual(stat.S_IMODE((self.runtime / 'latest-report.json').stat().st_mode), 0o600)

    def test_http_source_bearer_host_origin_transfer_and_duplicate_headers(self):
        with running_server(self.runtime) as server:
            for headers in ({'Authorization': 'Bearer bad'}, {'Host': 'attacker.invalid'},
                            {'Origin': 'http://192.0.2.10'}, {'Transfer-Encoding': 'chunked'}):
                self.assertEqual(request(server, headers=headers)[0], 403)
            server.config['device'] = '192.0.2.20'
            self.assertEqual(request(server)[0], 403)
            server.config['device'] = '127.0.0.1'
            common = ['GET /v1/release HTTP/1.1', 'Host: ' + server.authority,
                      'Authorization: Bearer ' + CONFIG['token']]
            for extra in ('Host: ' + server.authority, 'Authorization: Bearer ' + CONFIG['token']):
                self.assertEqual(raw_request(server, common + [extra])[0], 403)
            self.assertEqual(raw_request(server, common + ['Content-Length: 0', 'Content-Length: 0'])[0], 400)
            self.assertEqual(raw_request(server, common + ['Expect: 100-continue'])[0], 417)

    def test_http_routes_no_redirects_or_arbitrary_paths(self):
        with running_server(self.runtime) as server:
            for path in ('/v1/release?x=1', '/v1/apk/../config.json', '/v1/apk/%2e%2e/config.json',
                         '/v1/apk/' + 'a' * 64 + '/extra', 'http://other.invalid/v1/release', '/ready'):
                code, headers, _ = request(server, path=path)
                self.assertEqual(code, 404)
                self.assertNotIn('Location', headers)
            self.assertEqual(request(server, 'POST', '/v1/release', b'')[0], 404)
            self.assertEqual(request(server, 'HEAD')[0], 501)
            self.assertEqual(request(server, 'GET', body=b'x')[0], 400)

    def test_http_body_limits_content_type_and_truncation(self):
        with running_server(self.runtime) as server:
            common = ['POST /v1/report HTTP/1.1', 'Host: ' + server.authority,
                      'Authorization: Bearer ' + CONFIG['token'], 'Content-Type: application/json']
            for length, expected in (('32769', 413), ('0', 413), ('-1', 400), ('1e3', 400)):
                self.assertEqual(raw_request(server, common + ['Content-Length: ' + length])[0], expected)
            self.assertEqual(raw_request(server, common)[0], 400)
            self.assertEqual(raw_request(server, common + ['Content-Length: 2', 'Content-Length: 2'])[0], 400)
            self.assertEqual(raw_request(server, common + ['Content-Length: 100'], b'{}', shutdown=True)[0], 400)
            self.assertEqual(request(server, 'POST', '/v1/report', b'{}', {'Content-Type': 'text/plain'})[0], 415)
            for raw in (b'{"schema":1,"schema":1}', b'{"number":NaN}', b'\xff', M.encoded(report(reason=CONFIG['token']))):
                self.assertEqual(request(server, 'POST', '/v1/report', raw, {'Content-Type': 'application/json'})[0], 400)
            self.assertFalse((self.runtime / 'latest-report.json').exists())

    def test_latest_report_symlink_not_followed(self):
        store = self.store()
        target = self.base / 'unrelated'
        target.write_bytes(b'preserve')
        target.chmod(0o600)
        (self.runtime / 'latest-report.json').symlink_to(target)
        with self.assertRaises(OSError):
            store.report(report())
        self.assertEqual(target.read_bytes(), b'preserve')

    def test_local_withdraw_removes_only_current_release(self):
        store = self.store()
        release = self.publish(store)['release']
        artifact = store.apk(release['sha256'])
        store.report(report())
        self.assertIsNotNone(store.release())
        result = store.withdraw()
        self.assertTrue(result['withdrawn'])
        self.assertEqual(result['releaseId'], release['id'])
        self.assertIsNone(store.release())
        self.assertEqual(store.apk(release['sha256']), artifact)
        self.assertTrue((self.runtime / 'releases' / (release['id'] + '.json')).exists())
        self.assertTrue((self.runtime / 'latest-report.json').exists())
        self.assertFalse(store.withdraw()['withdrawn'])
        with running_server(self.runtime) as server:
            self.assertEqual(request(server, 'POST', '/v1/withdraw', b'{}')[0], 404)

    def test_home_report_roundtrip_keeps_regular_status_backwards_compatible(self):
        with running_server(self.runtime) as server:
            headers = {'Content-Type': 'application/json'}
            self.assertEqual(request(server, 'POST', '/v1/report', M.encoded(report()), headers)[0], 200)
            before = server.store.status()
            evidence = home_report()
            evidence['home']['preferences'][0]['filter'] = '<filter>home-private-evidence</filter>'
            code, _, raw = request(server, 'POST', '/v1/home-report', M.encoded(evidence), headers)
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(raw), {'ok': True})
            path = self.runtime / 'latest-home-report.json'
            saved = json.loads(path.read_bytes())
            self.assertEqual(set(saved), {'receivedAt', 'report'})
            self.assertIs(type(saved['receivedAt']), int)
            self.assertEqual(saved['report'], evidence)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(path.stat().st_nlink, 1)
            self.assertEqual(server.store.status(), before)
            code, _, raw = request(server, path='/internal/status')
            self.assertEqual(code, 200)
            self.assertNotIn(b'home-private-evidence', raw)
            self.assertNotIn(b'homeReport', raw)
            self.assertEqual(request(server, path='/v1/home-report')[0], 404)
            self.assertEqual(request(server, 'POST', '/v1/report', M.encoded(report(status='idle')), headers)[0], 200)
            self.assertEqual(json.loads(path.read_bytes()), saved)

    def test_home_report_requires_same_device_and_bearer(self):
        with running_server(self.runtime) as server:
            headers = {'Content-Type': 'application/json'}
            raw = M.encoded(home_report())
            self.assertEqual(request(server, 'POST', '/v1/home-report', raw,
                                     dict(headers, Authorization='Bearer wrong'))[0], 403)
            server.config['device'] = '192.0.2.20'
            self.assertEqual(request(server, 'POST', '/v1/home-report', raw, headers)[0], 403)
            self.assertFalse((self.runtime / 'latest-home-report.json').exists())

    def test_home_report_rejects_extra_fields_bad_types_and_limits(self):
        cases = [home_report(schema=True), home_report(package='net.quber.afactorymode'),
                 home_report(versionCode=True), home_report(versionCode=0), home_report(extra=1)]
        changes = ({'extra': 1}, {'resolved': 'x' * 257}, {'resolved': 'x\n'},
                   {'greetingEnabled': True}, {'greetingEnabled': -2}, {'greetingEnabled': 5},
                   {'candidates': ['x'] * 17}, {'candidates': [7]}, {'candidates': ['x' * 257]},
                   {'preferences': [{}]}, {'preferences': [{'component': 'x', 'filter': 'x', 'extra': 1}]},
                   {'preferences': [{'component': 'x', 'filter': 'x' * 2049}]},
                   {'preferences': [{'component': 'x' * 257, 'filter': 'x'}]},
                   {'preferences': [{'component': 'x', 'filter': '\x00'}]},
                   {'preferences': [{'component': 'x', 'filter': 'x'}] * 17},
                   {'preferences': [{'component': 'x', 'filter': 'x' * 2048}] * 5})
        for change in changes:
            value = home_report()
            value['home'].update(change)
            cases.append(value)
        with running_server(self.runtime) as server:
            for value in cases:
                with self.subTest(value=value):
                    code, _, _ = request(server, 'POST', '/v1/home-report', M.encoded(value),
                                         {'Content-Type': 'application/json'})
                    self.assertIn(code, (400, 413))
            self.assertFalse((self.runtime / 'latest-home-report.json').exists())

    def test_home_report_strict_json_transport_and_credential_rejection(self):
        with running_server(self.runtime) as server:
            common = ['POST /v1/home-report HTTP/1.1', 'Host: ' + server.authority,
                      'Authorization: Bearer ' + CONFIG['token'], 'Content-Type: application/json']
            self.assertEqual(raw_request(server, common + ['Content-Length: 8193'])[0], 413)
            self.assertEqual(raw_request(server, common + ['Content-Length: 2', 'Content-Length: 2'])[0], 400)
            self.assertEqual(raw_request(server, common + ['Content-Length: 100'], b'{}', shutdown=True)[0], 400)
            credential = home_report()
            credential['home']['resolved'] = CONFIG['token']
            for raw in (b'{"schema":1,"schema":1}', b'{"home":NaN}', M.encoded(credential)):
                self.assertEqual(request(server, 'POST', '/v1/home-report', raw,
                                         {'Content-Type': 'application/json'})[0], 400)
            self.assertFalse((self.runtime / 'latest-home-report.json').exists())

    def test_home_report_private_target_does_not_follow_symlinks(self):
        store = self.store()
        target = self.base / 'home-unrelated'
        target.write_bytes(b'unchanged')
        target.chmod(0o600)
        (self.runtime / 'latest-home-report.json').symlink_to(target)
        with self.assertRaises(OSError):
            store.home_report(home_report())
        self.assertEqual(target.read_bytes(), b'unchanged')

    def test_startup_report_roundtrip_private_without_changing_old_endpoints(self):
        with running_server(self.runtime) as server:
            headers = {'Content-Type': 'application/json'}
            self.assertEqual(request(server, 'POST', '/v1/report', M.encoded(report(status='checking')), headers)[0], 200)
            self.assertEqual(request(server, 'POST', '/v1/home-report', M.encoded(home_report()), headers)[0], 200)
            before = server.store.status()
            before_home = (self.runtime / 'latest-home-report.json').read_bytes()
            evidence = startup_report()
            evidence['startup']['bootId'] = 'private-boot-evidence'
            code, _, raw = request(server, 'POST', '/v1/startup-report', M.encoded(evidence), headers)
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(raw), {'ok': True})
            path = self.runtime / 'latest-startup-report.json'
            saved = json.loads(path.read_bytes())
            self.assertEqual(set(saved), {'receivedAt', 'report'})
            self.assertIs(type(saved['receivedAt']), int)
            self.assertEqual(saved['report'], evidence)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(path.stat().st_nlink, 1)
            self.assertEqual(server.store.status(), before)
            self.assertEqual((self.runtime / 'latest-home-report.json').read_bytes(), before_home)
            self.assertNotIn(b'private-boot-evidence', request(server, path='/internal/status')[2])
            self.assertEqual(request(server, path='/v1/startup-report')[0], 404)

    def test_startup_report_rejects_wrong_shapes_numbers_names_and_control_characters(self):
        changes = [(('schema',), True), (('package',), 'net.quber.afactorymode'), (('versionCode',), 0),
                   (('currentPrefs', 'enabled'), 1), (('currentPrefs', 'homeAttempted'), 'true'),
                   (('currentPrefs', 'homeConfigurationVersion'), -2), (('currentPrefs', 'status'), 'x' * 121),
                   (('currentPrefs', 'reason'), 'x\n'), (('startup', 'uptimeMs'), -1),
                   (('startup', 'uptimeMs'), True), (('startup', 'bootId'), 'x' * 65),
                   (('startup', 'properties', 'sys.boot_completed'), 'x' * 129),
                   (('startup', 'properties', 'unknown.property'), '1'),
                   (('startup', 'packages', 0, 'name'), 'arbitrary.package'),
                   (('startup', 'packages', 0, 'installed'), 0),
                   (('startup', 'packages', 0, 'versionCode'), -2),
                   (('startup', 'packages', 0, 'firstInstallTime'), 9223372036854775808),
                   (('startup', 'packages', 0, 'enabledState'), 5),
                   (('startup', 'packages', 0, 'sourceDir'), 'x\x00y'),
                   (('startup', 'components', 0, 'name'), 'arbitrary/Component'),
                   (('startup', 'components', 0, 'state'), 5),
                   (('startup', 'components', 0, 'state'), False),
                   (('startup', 'topActivities'), ['x'] * 6),
                   (('startup', 'topActivities'), ['x' * 257]),
                   (('startup', 'factoryMarker', 'exists'), 1),
                   (('startup', 'factoryMarker', 'uid'), -2),
                   (('startup', 'factoryMarker', 'mode'), 65536),
                   (('startup', 'factoryMarker', 'size'), -2),
                   (('startup', 'serviceComponents'), ['x'] * 17),
                   (('startup', 'serviceComponents'), ['x\t']),
                   (('startup', 'error'), 'x' * 121)]
        cases = [startup_report(extra=1)]
        for path, replacement in changes:
            value = startup_report()
            container = value
            for key in path[:-1]:
                container = container[key]
            container[path[-1]] = replacement
            cases.append(value)
        for field in ('packages', 'components'):
            value = startup_report()
            value['startup'][field][1] = copy.deepcopy(value['startup'][field][0])
            cases.append(value)
        for field in ('currentPrefs', 'startup'):
            value = startup_report()
            value[field]['extra'] = 'forbidden'
            cases.append(value)
        with running_server(self.runtime) as server:
            for index, value in enumerate(cases):
                with self.subTest(index=index):
                    self.assertEqual(request(server, 'POST', '/v1/startup-report', M.encoded(value),
                                             {'Content-Type': 'application/json'})[0], 400)
            self.assertFalse((self.runtime / 'latest-startup-report.json').exists())

    def test_startup_report_auth_body_limit_json_and_credential_rejection(self):
        with running_server(self.runtime) as server:
            headers = {'Content-Type': 'application/json'}
            value = M.encoded(startup_report())
            self.assertEqual(request(server, 'POST', '/v1/startup-report', value,
                                     dict(headers, Authorization='Bearer wrong'))[0], 403)
            server.config['device'] = '192.0.2.20'
            self.assertEqual(request(server, 'POST', '/v1/startup-report', value, headers)[0], 403)
            server.config['device'] = '127.0.0.1'
            common = ['POST /v1/startup-report HTTP/1.1', 'Host: ' + server.authority,
                      'Authorization: Bearer ' + CONFIG['token'], 'Content-Type: application/json']
            self.assertEqual(raw_request(server, common + ['Content-Length: 8193'])[0], 413)
            self.assertEqual(raw_request(server, common + ['Content-Length: 2', 'Content-Length: 2'])[0], 400)
            self.assertEqual(raw_request(server, common + ['Content-Length: 100'], b'{}', shutdown=True)[0], 400)
            secret = startup_report()
            secret['startup']['bootId'] = CONFIG['token']
            for raw in (b'{"schema":1,"schema":1}', b'{"startup":NaN}', M.encoded(secret)):
                self.assertEqual(request(server, 'POST', '/v1/startup-report', raw, headers)[0], 400)
            self.assertFalse((self.runtime / 'latest-startup-report.json').exists())

    def test_startup_report_allows_partial_unknown_evidence_and_bounded_modes(self):
        evidence = startup_report()
        evidence['startup']['packages'] = []
        evidence['startup']['components'] = []
        evidence['startup']['factoryMarker']['mode'] = 33152
        evidence['startup']['factoryMarker']['uid'] = 0
        self.assertEqual(M.validate_startup_report(evidence), evidence)
        store = self.store()
        store.startup_report(evidence)
        target = self.runtime / 'latest-startup-report.json'
        self.assertEqual(json.loads(target.read_bytes())['report'], evidence)

    def test_startup_report_private_target_rejects_symlinks(self):
        store = self.store()
        target = self.base / 'startup-unrelated'
        target.write_bytes(b'unchanged')
        target.chmod(0o600)
        (self.runtime / 'latest-startup-report.json').symlink_to(target)
        with self.assertRaises(OSError):
            store.startup_report(startup_report())
        self.assertEqual(target.read_bytes(), b'unchanged')

    def test_startup_package_flags_support_old_and_extended_exact_shapes(self):
        with running_server(self.runtime) as server:
            headers = {'Content-Type': 'application/json'}
            old = startup_report()
            self.assertEqual(request(server, 'POST', '/v1/startup-report', M.encoded(old), headers)[0], 200)
            extended = copy.deepcopy(old)
            for item, flags in zip(extended['startup']['packages'], (-2147483648, -1, 2147483647)):
                item.update(flags=flags, bootPermissionGranted=True)
            self.assertEqual(request(server, 'POST', '/v1/startup-report', M.encoded(extended), headers)[0], 200)
            for change in ({'flags': 0}, {'bootPermissionGranted': True},
                           {'flags': True, 'bootPermissionGranted': True},
                           {'flags': -2147483649, 'bootPermissionGranted': True},
                           {'flags': 2147483648, 'bootPermissionGranted': True},
                           {'flags': 1, 'bootPermissionGranted': 1}):
                malformed = copy.deepcopy(old)
                malformed['startup']['packages'][0].update(change)
                self.assertEqual(request(server, 'POST', '/v1/startup-report', M.encoded(malformed), headers)[0], 400)

    def test_crash_report_private_roundtrip_with_no_status_exposure(self):
        with running_server(self.runtime) as server:
            before = server.store.status()
            evidence = crash_report()
            evidence['crash']['entries'][0]['frames'].extend([
                {'className': 'net.quber.afactorymode.AFactoryModeMainActivity', 'methodName': '<init>',
                 'fileName': 'unknown', 'lineNumber': -2},
                {'className': 'net.quber.afactorymode.AFactoryModeMainActivity', 'methodName': '<clinit>',
                 'fileName': 'SourceFile', 'lineNumber': -1}])
            code, _, raw = request(server, 'POST', '/v1/crash-report', M.encoded(evidence), {'Content-Type': 'application/json'})
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(raw), {'ok': True})
            path = self.runtime / 'latest-crash-report.json'
            saved = json.loads(path.read_bytes())
            self.assertEqual(set(saved), {'receivedAt', 'report'})
            self.assertEqual(saved['report'], evidence)
            self.assertIs(type(saved['receivedAt']), int)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(path.stat().st_nlink, 1)
            self.assertEqual(server.store.status(), before)
            self.assertNotIn(b'RuntimeException', request(server, path='/internal/status')[2])
            self.assertEqual(request(server, path='/v1/crash-report')[0], 404)

    def test_crash_report_schema_identifier_and_evidence_limits(self):
        changes = [(('schema',), True), (('versionCode',), 0), (('package',), 'net.quber.afactorymode'),
                   (('crash', 'error'), 'x' * 121), (('crash', 'error'), 'x\x00'),
                   (('crash', 'entries', 0, 'timeMs'), -1), (('crash', 'entries', 0, 'timeMs'), True),
                   (('crash', 'entries', 0, 'timeMs'), 9223372036854775808),
                   (('crash', 'entries', 0, 'package'), 'other.package'),
                   (('crash', 'entries', 0, 'tag'), 'system_app_crash'),
                   (('crash', 'entries', 0, 'exception'), 'RuntimeException: private message'),
                   (('crash', 'entries', 0, 'exception'), 'a' * 161),
                   (('crash', 'entries', 0, 'frames', 0, 'className'), 'a..b'),
                   (('crash', 'entries', 0, 'frames', 0, 'className'), 'a/b'),
                   (('crash', 'entries', 0, 'frames', 0, 'methodName'), 'run()'),
                   (('crash', 'entries', 0, 'frames', 0, 'fileName'), '/private/WebView.java'),
                   (('crash', 'entries', 0, 'frames', 0, 'fileName'), '../WebView.java'),
                   (('crash', 'entries', 0, 'frames', 0, 'lineNumber'), -3),
                   (('crash', 'entries', 0, 'frames', 0, 'lineNumber'), 2147483648),
                   (('crash', 'entries', 0, 'frames', 0, 'lineNumber'), False)]
        cases = [crash_report(extra=1)]
        for path, replacement in changes:
            value = crash_report(); container = value
            for key in path[:-1]:
                container = container[key]
            container[path[-1]] = replacement
            cases.append(value)
        many = crash_report(); many['crash']['entries'] *= 5; cases.append(many)
        many = crash_report(); many['crash']['entries'][0]['frames'] *= 13; cases.append(many)
        extra = crash_report(); extra['crash']['entries'][0]['message'] = 'not accepted'; cases.append(extra)
        extra = crash_report(); extra['crash']['entries'][0]['frames'][0]['raw'] = 'not accepted'; cases.append(extra)
        oversized = crash_report(); frame = oversized['crash']['entries'][0]['frames'][0]
        frame.update(className='a' * 160, methodName='b' * 160, fileName='c' * 155 + '.java')
        oversized['crash']['entries'][0]['frames'] *= 8
        self.assertGreater(len(M.encoded(oversized['crash'])), 4096)
        self.assertLess(len(M.encoded(oversized)), 8192)
        cases.append(oversized)
        with running_server(self.runtime) as server:
            for index, value in enumerate(cases):
                with self.subTest(index=index):
                    self.assertEqual(request(server, 'POST', '/v1/crash-report', M.encoded(value),
                                             {'Content-Type': 'application/json'})[0], 400)
            self.assertFalse((self.runtime / 'latest-crash-report.json').exists())

    def test_crash_report_auth_transport_and_duplicate_json(self):
        with running_server(self.runtime) as server:
            headers = {'Content-Type': 'application/json'}
            raw = M.encoded(crash_report())
            self.assertEqual(request(server, 'POST', '/v1/crash-report', raw,
                                     dict(headers, Authorization='Bearer wrong'))[0], 403)
            server.config['device'] = '192.0.2.20'
            self.assertEqual(request(server, 'POST', '/v1/crash-report', raw, headers)[0], 403)
            server.config['device'] = '127.0.0.1'
            common = ['POST /v1/crash-report HTTP/1.1', 'Host: ' + server.authority,
                      'Authorization: Bearer ' + CONFIG['token'], 'Content-Type: application/json']
            self.assertEqual(raw_request(server, common + ['Content-Length: 8193'])[0], 413)
            self.assertEqual(raw_request(server, common + ['Content-Length: 2', 'Content-Length: 2'])[0], 400)
            self.assertEqual(raw_request(server, common + ['Transfer-Encoding: chunked', 'Content-Length: 2'])[0], 403)
            self.assertEqual(raw_request(server, common + ['Content-Length: 100'], b'{}', shutdown=True)[0], 400)
            repeated = raw.replace(b'"lineNumber":100', b'"lineNumber":100,"lineNumber":101')
            self.assertNotEqual(raw, repeated)
            secret = crash_report(); secret['crash']['error'] = CONFIG['token']
            for value in (repeated, b'{"schema":NaN}', M.encoded(secret)):
                self.assertEqual(request(server, 'POST', '/v1/crash-report', value, headers)[0], 400)
            self.assertFalse((self.runtime / 'latest-crash-report.json').exists())

    def test_crash_report_empty_and_native_entries_and_symlink_rejection(self):
        value = crash_report()
        value['crash']['entries'] = []
        value['crash']['error'] = 'none_found'
        self.assertEqual(M.validate_crash_report(value), value)
        native = crash_report()
        native['crash']['entries'][0].update(package='net.quber.afactorymode', tag='data_app_native_crash', exception='unknown', frames=[])
        self.assertEqual(M.validate_crash_report(native), native)
        store = self.store()
        target = self.base / 'crash-unrelated'
        target.write_bytes(b'unchanged'); target.chmod(0o600)
        (self.runtime / 'latest-crash-report.json').symlink_to(target)
        with self.assertRaises(OSError):
            store.crash_report(value)
        self.assertEqual(target.read_bytes(), b'unchanged')

    def test_uart_report_private_roundtrip_replay_and_no_status_or_action(self):
        with running_server(self.runtime) as server:
            headers = {'Content-Type': 'application/json'}
            self.assertEqual(request(server, 'POST', '/v1/report', M.encoded(report()), headers)[0], 200)
            before = server.store.status()
            evidence = uart_report()
            path = self.runtime / 'latest-uart-report.json'
            for received in (1000, 2000):
                with mock.patch.object(M.time, 'time', return_value=received), \
                        mock.patch.object(M, 'command', side_effect=AssertionError('report executed a command')):
                    code, _, raw = request(server, 'POST', '/v1/uart-report', M.encoded(evidence), headers)
                self.assertEqual(code, 200)
                self.assertEqual(json.loads(raw), {'ok': True})
                self.assertEqual(json.loads(path.read_bytes()), {'receivedAt': received, 'report': evidence})
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                self.assertEqual(path.stat().st_nlink, 1)
            self.assertEqual(server.store.status(), before)
            self.assertNotIn(b'uart', request(server, path='/internal/status')[2])
            self.assertEqual(request(server, path='/v1/uart-report')[0], 404)
            self.assertEqual(request(server, 'POST', '/v1/uart-probe', b'{}', headers)[0], 404)
            self.assertEqual(request(server, 'POST', '/v1/report', M.encoded(report(status='idle')), headers)[0], 200)
            self.assertEqual(json.loads(path.read_bytes())['report'], evidence)

    def test_uart_report_accepts_bounded_failure_evidence(self):
        cases = []
        timeout = uart_report()
        timeout['result'].update(status='error', reason='uart_timeout')
        timeout['result']['uart'].update(matched=False, ackWritten=False)
        cases.append(timeout)
        restore_failure = uart_report()
        restore_failure['result'].update(status='error', reason='uart_termios_restore_failed')
        restore_failure['result']['uart']['termiosRestored'] = False
        cases.append(restore_failure)
        for state in ('unobserved', 'active', 'unavailable'):
            value = uart_report()
            value['result'].update(status='error', reason='uart_console_active')
            value['result']['uart']['consoleState'] = state
            value['result']['uart'].update(receivedBytes=0, receivedLines=0)
            for key in ('deviceVerified', 'readyWritten', 'matched', 'ackWritten', 'termiosChanged', 'termiosRestored'):
                value['result']['uart'][key] = False
            cases.append(value)
        with running_server(self.runtime) as server:
            for value in cases:
                self.assertEqual(request(server, 'POST', '/v1/uart-report', M.encoded(value),
                                         {'Content-Type': 'application/json'})[0], 200)
                self.assertEqual(json.loads((self.runtime / 'latest-uart-report.json').read_bytes())['report'], value)

    def test_uart_report_rejects_wrong_shapes_types_and_unbounded_values(self):
        changes = [(('schema',), True), (('schema',), 2), (('package',), 'net.quber.afactorymode'),
                   (('versionCode',), True), (('versionCode',), 49), (('versionCode',), 51),
                   (('result',), []), (('result', 'status'), 'installed'), (('result', 'status'), True),
                   (('result', 'reason'), 'uart_timeout;reboot'), (('result', 'reason'), 'uart_timeout\n'),
                   (('result', 'reason'), 'unregistered_reason'),
                   (('result', 'reason'), 'x' * 81), (('result', 'reason'), None),
                   (('result', 'uart'), []), (('result', 'uart', 'schema'), True),
                   (('result', 'uart', 'schema'), 2), (('result', 'uart', 'nonce'), 'F' * 16),
                   (('result', 'uart', 'nonce'), '0' * 15), (('result', 'uart', 'nonce'), '0' * 17),
                   (('result', 'uart', 'nonce'), 123), (('result', 'uart', 'maximumMs'), True),
                   (('result', 'uart', 'maximumMs'), 24999), (('result', 'uart', 'maximumMs'), 25000.0),
                   (('result', 'uart', 'nativeSha256'), 'B' * 64),
                   (('result', 'uart', 'nativeSha256'), 'b' * 63),
                   (('result', 'uart', 'nativeSha256'), None),
                   (('result', 'uart', 'consoleState'), 'running')]
        for field in ('deviceVerified', 'readyWritten', 'matched', 'ackWritten', 'termiosChanged', 'termiosRestored'):
            changes.append((('result', 'uart', field), 1))
        cases = [uart_report(action='probe')]
        for path, replacement in changes:
            value = uart_report(); container = value
            for key in path[:-1]:
                container = container[key]
            container[path[-1]] = replacement
            cases.append(value)
        for path in ((), ('result',), ('result', 'uart')):
            extra = uart_report(); container = extra
            for key in path:
                container = container[key]
            container['command'] = 'id'
            cases.append(extra)
        for key in uart_report()['result']['uart']:
            missing = uart_report(); del missing['result']['uart'][key]; cases.append(missing)
        with running_server(self.runtime) as server:
            for index, value in enumerate(cases):
                with self.subTest(index=index):
                    self.assertEqual(request(server, 'POST', '/v1/uart-report', M.encoded(value),
                                             {'Content-Type': 'application/json'})[0], 400)
            self.assertFalse((self.runtime / 'latest-uart-report.json').exists())

    def test_uart_interrupted_attempt_accepts_only_unobserved_failure(self):
        value = uart_report()
        value['result'].update(status='error', reason='uart_attempt_interrupted')
        uart = value['result']['uart']
        uart['consoleState'] = 'unobserved'
        uart.update(receivedBytes=0, receivedLines=0)
        booleans = ('deviceVerified', 'readyWritten', 'matched', 'ackWritten', 'termiosChanged', 'termiosRestored')
        for key in booleans:
            uart[key] = False
        with running_server(self.runtime) as server:
            headers = {'Content-Type': 'application/json'}
            with mock.patch.object(M, 'command', side_effect=AssertionError('interrupted report executed a command')):
                self.assertEqual(request(server, 'POST', '/v1/uart-report', M.encoded(value), headers)[0], 200)
            path = self.runtime / 'latest-uart-report.json'
            before = path.read_bytes()
            changes = [(('status',), 'ok')]
            changes.extend((('uart', 'consoleState'), state) for state in ('absent', 'stopped', 'active', 'unavailable'))
            changes.extend((('uart', key), True) for key in booleans)
            for keys, replacement in changes:
                bad = copy.deepcopy(value); target = bad['result']
                for key in keys[:-1]:
                    target = target[key]
                target[keys[-1]] = replacement
                with self.subTest(keys=keys, replacement=replacement):
                    self.assertEqual(request(server, 'POST', '/v1/uart-report', M.encoded(bad), headers)[0], 400)
                    self.assertEqual(path.read_bytes(), before)
            fallback = copy.deepcopy(value)
            fallback['result']['reason'] = 'uart_helper_unavailable'
            self.assertEqual(M.validate_uart_report(fallback), fallback)
            fallback['result']['uart']['consoleState'] = 'stopped'
            with self.assertRaises(ValueError):
                M.validate_uart_report(fallback)

    def test_uart_receive_counts_are_bounded_and_consistent(self):
        changes = [('receivedBytes', -1), ('receivedBytes', 4097), ('receivedBytes', True),
                   ('receivedBytes', 35.0), ('receivedLines', -1), ('receivedLines', 4097),
                   ('receivedLines', True), ('receivedLines', 1.0),
                   ('receivedLines', 36), ('receivedBytes', 34), ('receivedLines', 0)]
        with running_server(self.runtime) as server:
            headers = {'Content-Type': 'application/json'}
            for key, replacement in changes:
                bad = uart_report(); bad['result']['uart'][key] = replacement
                with self.subTest(key=key, replacement=replacement):
                    self.assertEqual(request(server, 'POST', '/v1/uart-report', M.encoded(bad), headers)[0], 400)
            self.assertFalse((self.runtime / 'latest-uart-report.json').exists())
            for received, lines in ((0, 0), (35, 1), (64, 2), (4096, 4096)):
                timeout = uart_report()
                timeout['result'].update(status='error', reason='uart_timeout')
                timeout['result']['uart'].update(matched=False, ackWritten=False,
                                               receivedBytes=received, receivedLines=lines)
                self.assertEqual(request(server, 'POST', '/v1/uart-report', M.encoded(timeout), headers)[0], 200)
                saved = json.loads((self.runtime / 'latest-uart-report.json').read_bytes())
                self.assertEqual(saved['report']['result']['uart']['receivedBytes'], received)
                self.assertEqual(saved['report']['result']['uart']['receivedLines'], lines)
            for reason in ('uart_attempt_interrupted', 'uart_helper_unavailable', 'uart_preflight'):
                bad = uart_report()
                bad['result'].update(status='error', reason=reason)
                bad['result']['uart']['consoleState'] = 'unobserved'
                for field in ('deviceVerified', 'readyWritten', 'matched', 'ackWritten', 'termiosChanged', 'termiosRestored'):
                    bad['result']['uart'][field] = False
                self.assertEqual(request(server, 'POST', '/v1/uart-report', M.encoded(bad), headers)[0], 400)

    def test_uart_report_rejects_inconsistent_success_and_event_ordering(self):
        cases = []
        for key in ('deviceVerified', 'readyWritten', 'matched', 'ackWritten', 'termiosChanged', 'termiosRestored'):
            value = uart_report(); value['result']['uart'][key] = False; cases.append(value)
        for state in ('unobserved', 'active', 'unavailable'):
            value = uart_report(); value['result']['uart']['consoleState'] = state; cases.append(value)
        value = uart_report(); value['result']['status'] = 'error'; cases.append(value)
        value = uart_report(); value['result']['reason'] = 'uart_timeout'; cases.append(value)
        for key in ('deviceVerified', 'readyWritten', 'matched', 'termiosChanged'):
            value = uart_report(); value['result'].update(status='error', reason='uart_termios_restore_failed')
            value['result']['uart'][key] = False; cases.append(value)
        with running_server(self.runtime) as server:
            for index, value in enumerate(cases):
                with self.subTest(index=index):
                    self.assertEqual(request(server, 'POST', '/v1/uart-report', M.encoded(value),
                                             {'Content-Type': 'application/json'})[0], 400)
            self.assertFalse((self.runtime / 'latest-uart-report.json').exists())

    def test_uart_report_requires_device_host_bearer_and_no_browser_origin(self):
        with running_server(self.runtime) as server:
            raw = M.encoded(uart_report())
            for extra in ({'Authorization': 'Bearer wrong'}, {'Host': 'other.local'},
                          {'Origin': 'http://localhost'}, {'Transfer-Encoding': 'chunked'}):
                self.assertEqual(request(server, 'POST', '/v1/uart-report', raw,
                                         dict({'Content-Type': 'application/json'}, **extra))[0], 403)
            server.config['device'] = CONFIG['device']
            self.assertEqual(request(server, 'POST', '/v1/uart-report', raw,
                                     {'Content-Type': 'application/json'})[0], 403)
            server.config['device'] = '127.0.0.1'
            common = ['POST /v1/uart-report HTTP/1.1', 'Host: ' + server.authority,
                      'Authorization: Bearer ' + CONFIG['token'], 'Content-Type: application/json',
                      'Content-Length: ' + str(len(raw))]
            for repeated in ('Host: ' + server.authority, 'Authorization: Bearer ' + CONFIG['token']):
                self.assertEqual(raw_request(server, common + [repeated], raw)[0], 403)
            self.assertFalse((self.runtime / 'latest-uart-report.json').exists())

    def test_uart_report_transport_limits_and_strict_json(self):
        with running_server(self.runtime) as server:
            common = ['POST /v1/uart-report HTTP/1.1', 'Host: ' + server.authority,
                      'Authorization: Bearer ' + CONFIG['token'], 'Content-Type: application/json']
            for length in ('0', str(M.MAX_UART_REPORT + 1)):
                self.assertEqual(raw_request(server, common + ['Content-Length: ' + length])[0], 413)
            self.assertEqual(raw_request(server, common + ['Content-Length: 2', 'Content-Length: 2'], b'{}')[0], 400)
            self.assertEqual(raw_request(server, common + ['Content-Length: 100'], b'{}', shutdown=True)[0], 400)
            raw = M.encoded(uart_report())
            duplicate = raw.replace(b'"maximumMs":25000', b'"maximumMs":25000,"maximumMs":25000')
            secret = uart_report(); secret['result']['reason'] = CONFIG['token']
            for value in (duplicate, b'{"schema":NaN}', b'{"schema":Infinity}', M.encoded(secret)):
                self.assertEqual(request(server, 'POST', '/v1/uart-report', value,
                                         {'Content-Type': 'application/json'})[0], 400)
            self.assertEqual(request(server, 'POST', '/v1/uart-report', raw, {'Content-Type': 'text/plain'})[0], 415)
            self.assertFalse((self.runtime / 'latest-uart-report.json').exists())
            padded = raw + b' ' * (M.MAX_UART_REPORT - len(raw))
            self.assertEqual(request(server, 'POST', '/v1/uart-report', padded,
                                     {'Content-Type': 'application/json'})[0], 200)

    def test_uart_invalid_update_preserves_last_report(self):
        store = self.store()
        store.uart_report(uart_report())
        path = self.runtime / 'latest-uart-report.json'
        before = path.read_bytes()
        bad = uart_report(); bad['result']['uart']['termiosRestored'] = False
        with self.assertRaises(ValueError):
            store.uart_report(bad)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(any(p.name.startswith('.pending-') for p in self.runtime.iterdir()))

    def test_uart_private_target_rejects_symlinks_and_hardlinks(self):
        store = self.store()
        target = self.base / 'uart-unrelated'
        target.write_bytes(b'unchanged'); target.chmod(0o600)
        path = self.runtime / 'latest-uart-report.json'
        path.symlink_to(target)
        with self.assertRaises(OSError):
            store.uart_report(uart_report())
        self.assertEqual(target.read_bytes(), b'unchanged')
        path.unlink(); os.link(target, path)
        with self.assertRaises(ValueError):
            store.uart_report(uart_report())
        self.assertEqual(target.read_bytes(), b'unchanged')
        self.assertFalse(any(p.name.startswith('.pending-') for p in self.runtime.iterdir()))

    def test_factory_overlay_private_replay_history_is_bounded_without_actions(self):
        with running_server(self.runtime) as server:
            headers = {'Content-Type': 'application/json'}
            self.assertEqual(request(server, 'POST', '/v1/uart-report', M.encoded(uart_report()), headers)[0], 200)
            uart_before = (self.runtime / 'latest-uart-report.json').read_bytes()
            status_before = server.store.status()
            evidence = factory_overlay_report()
            for received in range(1000, 1000 + M.FACTORY_OVERLAY_HISTORY_LIMIT + 1):
                with mock.patch.object(M.time, 'time', return_value=received), \
                        mock.patch.object(M, 'command', side_effect=AssertionError('report executed a command')):
                    code, _, raw = request(server, 'POST', '/v1/factory-overlay-report', M.encoded(evidence), headers)
                self.assertEqual(code, 200)
                self.assertEqual(json.loads(raw), {'ok': True})
            latest = json.loads((self.runtime / 'latest-factory-overlay-report.json').read_bytes())
            history = json.loads((self.runtime / 'factory-overlay-report-history.json').read_bytes())
            self.assertEqual(latest, {'receivedAt': 1016, 'report': evidence})
            self.assertEqual(set(history), {'schema', 'reports'})
            self.assertEqual(history['schema'], 1)
            self.assertEqual(len(history['reports']), 16)
            self.assertEqual([entry['receivedAt'] for entry in history['reports']], list(range(1001, 1017)))
            self.assertTrue(all(entry['report'] == evidence for entry in history['reports']))
            self.assertEqual(history['reports'][-1], latest)
            for name in ('latest-factory-overlay-report.json', 'factory-overlay-report-history.json'):
                path = self.runtime / name
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                self.assertEqual(path.stat().st_nlink, 1)
                self.assertLessEqual(path.stat().st_size, M.MAX_REPORT)
            self.assertEqual(server.store.status(), status_before)
            self.assertNotIn(b'overlay', request(server, path='/internal/status')[2])
            self.assertEqual(request(server, path='/v1/factory-overlay-report')[0], 404)
            self.assertEqual(request(server, 'POST', '/v1/factory-overlay-dismiss', b'{}', headers)[0], 404)
            self.assertEqual((self.runtime / 'latest-uart-report.json').read_bytes(), uart_before)
            self.assertEqual(request(server, 'POST', '/v1/uart-report', M.encoded(uart_report(versionCode=51)), headers)[0], 400)
            updated = factory_overlay_report(versionCode=52)
            with mock.patch.object(M.time, 'time', return_value=2000):
                self.assertEqual(request(server, 'POST', '/v1/factory-overlay-report', M.encoded(updated), headers)[0], 200)
            latest = json.loads((self.runtime / 'latest-factory-overlay-report.json').read_bytes())
            history = json.loads((self.runtime / 'factory-overlay-report-history.json').read_bytes())
            self.assertEqual(latest, {'receivedAt': 2000, 'report': updated})
            self.assertEqual(len(history['reports']), 16)
            self.assertEqual(history['reports'][-1], latest)
            self.assertEqual([entry['receivedAt'] for entry in history['reports'][:-1]], list(range(1002, 1017)))
            self.assertTrue(all(entry['report'] == evidence for entry in history['reports'][:-1]))

    def test_factory_overlay_absent_guard_failure_and_fresh_fallbacks(self):
        cases = []
        absent = factory_overlay_report()
        absent['result']['reason'] = 'overlay_absent'
        absent['result']['overlay'].update(bdinfoState='unobserved', factoryFlagState='unobserved',
                                           matchingWindowCount=0, pid=0, windowVerified=False,
                                           processVerified=False, serviceStopRequested=False, serviceStopped=False,
                                           signalSent=False, processGone=False)
        cases.append(absent)
        failed = factory_overlay_report()
        failed['result'].update(status='error', reason='overlay_not_cleared')
        failed['result']['overlay'].update(processGone=False, windowGone=False)
        cases.append(failed)
        for reason in ('overlay_helper_unavailable', 'overlay_attempt_interrupted'):
            value = copy.deepcopy(absent)
            value['result'].update(status='error', reason=reason)
            value['result']['overlay'].update(windowCount=0, windowGone=False)
            cases.append(value)
        with running_server(self.runtime) as server:
            for value in cases:
                self.assertEqual(request(server, 'POST', '/v1/factory-overlay-report', M.encoded(value),
                                         {'Content-Type': 'application/json'})[0], 200)
                saved = json.loads((self.runtime / 'latest-factory-overlay-report.json').read_bytes())
                self.assertEqual(saved['report'], value)

    def test_factory_overlay_rejects_extra_fields_types_and_out_of_range_values(self):
        changes = [(('schema',), True), (('schema',), 2), (('package',), 'net.quber.afactorymode'),
                   (('versionCode',), True), (('versionCode',), 50), (('versionCode',), 53),
                   (('result',), []), (('result', 'status'), 'installed'), (('result', 'status'), False),
                   (('result', 'reason'), 'unknown'), (('result', 'reason'), 'overlay_dismissed\n'),
                   (('result', 'overlay'), []), (('result', 'overlay', 'schema'), True),
                   (('result', 'overlay', 'bdinfoState'), 'deviceid-value'),
                   (('result', 'overlay', 'factoryFlagState'), 'none'),
                   (('result', 'overlay', 'windowCount'), True), (('result', 'overlay', 'windowCount'), -1),
                   (('result', 'overlay', 'windowCount'), 257), (('result', 'overlay', 'windowCount'), 3.0),
                   (('result', 'overlay', 'matchingWindowCount'), True),
                   (('result', 'overlay', 'matchingWindowCount'), -1),
                   (('result', 'overlay', 'matchingWindowCount'), 4),
                   (('result', 'overlay', 'pid'), True), (('result', 'overlay', 'pid'), -1),
                   (('result', 'overlay', 'pid'), 4194305), (('result', 'overlay', 'pid'), 42.0)]
        for key in ('windowVerified', 'processVerified', 'serviceStopRequested', 'serviceStopped',
                    'signalSent', 'processGone', 'windowGone'):
            changes.append((('result', 'overlay', key), 1))
        cases = []
        for path, replacement in changes:
            value = factory_overlay_report(); target = value
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = replacement; cases.append(value)
        for key in factory_overlay_report()['result']['overlay']:
            value = factory_overlay_report(); del value['result']['overlay'][key]; cases.append(value)
        for container in ((), ('result',), ('result', 'overlay')):
            for extra in ('action', 'serial', 'deviceId', 'rawDump', 'secret'):
                value = factory_overlay_report(); target = value
                for key in container:
                    target = target[key]
                target[extra] = 'not accepted'; cases.append(value)
        with running_server(self.runtime) as server:
            for index, value in enumerate(cases):
                with self.subTest(index=index):
                    self.assertEqual(request(server, 'POST', '/v1/factory-overlay-report', M.encoded(value),
                                             {'Content-Type': 'application/json'})[0], 400)
            self.assertFalse((self.runtime / 'latest-factory-overlay-report.json').exists())
            self.assertFalse((self.runtime / 'factory-overlay-report-history.json').exists())

    def test_factory_overlay_rejects_inconsistent_evidence_without_overwriting(self):
        store = self.store(); store.factory_overlay_report(factory_overlay_report())
        latest = self.runtime / 'latest-factory-overlay-report.json'
        history = self.runtime / 'factory-overlay-report-history.json'
        before = (latest.read_bytes(), history.read_bytes())
        changes = {'matchingWindowCount': 0, 'pid': 1, 'bdinfoState': 'missing', 'factoryFlagState': 'present',
                   'windowVerified': False, 'processVerified': False, 'serviceStopRequested': False,
                   'serviceStopped': False, 'signalSent': False, 'processGone': False, 'windowGone': False}
        cases = []
        for key, replacement in changes.items():
            value = factory_overlay_report(); value['result']['overlay'][key] = replacement; cases.append(value)
        for change in ({'status': 'error'}, {'reason': 'overlay_deadline'},
                       {'reason': 'overlay_absent'}, {'status': 'error', 'reason': 'overlay_attempt_interrupted'}):
            value = factory_overlay_report(); value['result'].update(change); cases.append(value)
        removed_without_signal = factory_overlay_report()
        removed_without_signal['result'].update(status='error', reason='overlay_deadline')
        removed_without_signal['result']['overlay'].update(signalSent=False, processGone=False)
        cases.append(removed_without_signal)
        for index, value in enumerate(cases):
            with self.subTest(index=index), self.assertRaises(ValueError):
                store.factory_overlay_report(value)
            self.assertEqual((latest.read_bytes(), history.read_bytes()), before)

    def test_factory_overlay_auth_and_strict_bounded_transport(self):
        with running_server(self.runtime) as server:
            headers = {'Content-Type': 'application/json'}
            raw = M.encoded(factory_overlay_report())
            for extra in ({'Authorization': 'Bearer wrong'}, {'Host': 'other.local'}, {'Origin': 'http://localhost'},
                          {'Transfer-Encoding': 'chunked'}):
                self.assertEqual(request(server, 'POST', '/v1/factory-overlay-report', raw,
                                         dict(headers, **extra))[0], 403)
            server.config['device'] = CONFIG['device']
            self.assertEqual(request(server, 'POST', '/v1/factory-overlay-report', raw, headers)[0], 403)
            server.config['device'] = '127.0.0.1'
            common = ['POST /v1/factory-overlay-report HTTP/1.1', 'Host: ' + server.authority,
                      'Authorization: Bearer ' + CONFIG['token'], 'Content-Type: application/json']
            for length in ('0', '4097'):
                self.assertEqual(raw_request(server, common + ['Content-Length: ' + length])[0], 413)
            self.assertEqual(raw_request(server, common + ['Content-Length: 2', 'Content-Length: 2'], b'{}')[0], 400)
            self.assertEqual(raw_request(server, common + ['Content-Length: 100'], b'{}', shutdown=True)[0], 400)
            self.assertEqual(raw_request(server, common + ['Authorization: Bearer ' + CONFIG['token'],
                                                          'Content-Length: 2'], b'{}')[0], 403)
            repeated = raw.replace(b'"windowCount":3', b'"windowCount":3,"windowCount":3')
            self.assertNotEqual(repeated, raw)
            secret = factory_overlay_report(); secret['result']['reason'] = CONFIG['token']
            for value in (repeated, b'{"schema":NaN}', b'{"schema":Infinity}', M.encoded(secret)):
                self.assertEqual(request(server, 'POST', '/v1/factory-overlay-report', value, headers)[0], 400)
            self.assertEqual(request(server, 'POST', '/v1/factory-overlay-report', raw,
                                     {'Content-Type': 'text/plain'})[0], 415)
            self.assertFalse((self.runtime / 'latest-factory-overlay-report.json').exists())

    def test_factory_overlay_latest_and_history_reject_links(self):
        store = self.store()
        target = self.base / 'unrelated'; target.write_bytes(b'keep'); target.chmod(0o600)
        for name in ('latest-factory-overlay-report.json', 'factory-overlay-report-history.json'):
            path = self.runtime / name
            for hardlink in (False, True):
                if hardlink:
                    os.link(target, path)
                else:
                    path.symlink_to(target)
                with self.assertRaises((OSError, ValueError)):
                    store.factory_overlay_report(factory_overlay_report())
                self.assertEqual(target.read_bytes(), b'keep')
                path.unlink()
                self.assertFalse((self.runtime / 'latest-factory-overlay-report.json').exists())
                self.assertFalse((self.runtime / 'factory-overlay-report-history.json').exists())
        self.assertFalse(any(p.name.startswith('.pending-') for p in self.runtime.iterdir()))

    def test_factory_overlay_invalid_existing_history_fails_closed(self):
        store = self.store(); evidence = factory_overlay_report(); store.factory_overlay_report(evidence)
        latest = self.runtime / 'latest-factory-overlay-report.json'
        before = latest.read_bytes()
        path = self.runtime / 'factory-overlay-report-history.json'
        entry = {'receivedAt': 1000, 'report': evidence}
        cases = [{'schema': True, 'reports': []}, {'schema': 1, 'reports': [entry] * 17},
                 {'schema': 1, 'reports': [dict(entry, receivedAt=True)]},
                 {'schema': 1, 'reports': [dict(entry, command='not accepted')]},
                 {'schema': 1, 'reports': [{'receivedAt': 1000, 'report': factory_overlay_report(versionCode=50)}]}]
        for value in cases:
            raw = M.encoded(value); path.write_bytes(raw)
            with self.assertRaises(ValueError):
                store.factory_overlay_report(evidence)
            self.assertEqual(latest.read_bytes(), before)
            self.assertEqual(path.read_bytes(), raw)


    def test_console_private_report_replay_has_no_actions_or_public_readback(self):
        with running_server(self.runtime) as server:
            headers = {'Content-Type': 'application/json'}
            for path, value in (('/v1/uart-report', uart_report()),
                                ('/v1/factory-overlay-report', factory_overlay_report(versionCode=52))):
                self.assertEqual(request(server, 'POST', path, M.encoded(value), headers)[0], 200)
            old = {p.name: p.read_bytes() for p in self.runtime.glob('*report*.json')}
            evidence = console_report()
            for timestamp in (1000, 1001):
                with mock.patch.object(M.time, 'time', return_value=timestamp), \
                        mock.patch.object(M, 'command', side_effect=AssertionError('report executed command')):
                    code, _, raw = request(server, 'POST', '/v1/console-report', M.encoded(evidence), headers)
                self.assertEqual((code, json.loads(raw)), (200, {'ok': True}))
            path = self.runtime / 'latest-console-report.json'
            self.assertEqual(json.loads(path.read_bytes()), {'receivedAt': 1001, 'report': evidence})
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(path.stat().st_nlink, 1)
            self.assertEqual({name: (self.runtime / name).read_bytes() for name in old}, old)
            self.assertEqual(request(server, path='/v1/console-report')[0], 404)
            self.assertEqual(request(server, 'POST', '/v1/console-start', b'{}', headers)[0], 404)
            self.assertFalse((self.runtime / 'console-report-history.json').exists())
            self.assertNotIn('console', server.store.status())

    def test_console_partial_and_empty_fallbacks(self):
        partial = console_report()
        partial['console'].update(status='partial', reason='console_partial')
        partial['console']['service']['state'] = 'unreadable'
        fallback = console_report()
        c = fallback['console']; c.update(status='error', reason='console_preflight')
        c['procConsoles'] = {'state': 'unobserved', 'entries': []}
        c['active'] = {'state': 'unobserved', 'names': []}
        c['bootConsole'] = {'state': 'unobserved', 'name': ''}
        c['service'] = {'state': 'unobserved'}
        c['nodes'] = {key: {'state': 'unobserved', 'major': 0, 'minor': 0, 'uid': 0, 'mode': 0}
                      for key in ('console', 'uart')}
        helper = copy.deepcopy(fallback); helper['console']['reason'] = 'console_helper_unavailable'
        with running_server(self.runtime) as server:
            for value in (partial, fallback, helper):
                self.assertEqual(request(server, 'POST', '/v1/console-report', M.encoded(value),
                                         {'Content-Type': 'application/json'})[0], 200)
                self.assertEqual(json.loads((self.runtime / 'latest-console-report.json').read_bytes())['report'], value)

    def test_console_exact_schema_versions_types_and_privacy(self):
        changes = [(('schema',), True), (('schema',), 2), (('package',), 'net.quber.afactorymode'),
                   (('versionCode',), 50), (('versionCode',), 51), (('versionCode',), 52),
                   (('versionCode',), 54), (('versionCode',), 53.0), (('versionCode',), True),
                   (('console', 'schema'), True), (('console', 'reason'), 'console_start'),
                   (('console', 'status'), True), (('console', 'service', 'state'), 'root'),
                   (('console', 'bootConsole', 'name'), 'secret serial'),
                   (('console', 'active', 'names'), ['ttyAMA0', 'ttyAMA0']),
                   (('console', 'active', 'names'), ['ttyAMA0'] * 9),
                   (('console', 'active', 'names'), ['/dev/ttyAMA0']),
                   (('console', 'active', 'names'), ['ttyAMA0\n']),
                   (('console', 'active', 'names'), ['ttyAMA1000']),
                   (('console', 'nodes', 'uart', 'state'), 'symlink')]
        for key, maximum in (('major', 4095), ('minor', 1048575), ('uid', 2147483647), ('mode', 4095)):
            for value in (True, 0.0, -1, maximum + 1):
                changes.append((('console', 'nodes', 'console', key), value))
        cases = []
        for keys, value in changes:
            bad = console_report(); target = bad
            for key in keys[:-1]: target = target[key]
            target[keys[-1]] = value; cases.append(bad)
        for field, value in (('enabled', 1), ('preferred', 0), ('major', True), ('minor', -1), ('name', 'identifier')):
            bad = console_report(); bad['console']['procConsoles']['entries'][0][field] = value; cases.append(bad)
        bad = console_report(); bad['console']['procConsoles']['entries'] *= 2; cases.append(bad)
        for keys in ((), ('console',), ('console', 'procConsoles'), ('console', 'active'),
                     ('console', 'bootConsole'), ('console', 'service'), ('console', 'nodes'),
                     ('console', 'nodes', 'uart')):
            for private_key in ('serial', 'mac', 'token', 'raw', 'command'):
                bad = console_report(); target = bad
                for key in keys: target = target[key]
                target[private_key] = 'not accepted'; cases.append(bad)
        for field in console_report()['console']:
            bad = console_report(); del bad['console'][field]; cases.append(bad)
        with running_server(self.runtime) as server:
            for index, value in enumerate(cases):
                with self.subTest(index=index):
                    self.assertEqual(request(server, 'POST', '/v1/console-report', M.encoded(value),
                                             {'Content-Type': 'application/json'})[0], 400)
            self.assertFalse((self.runtime / 'latest-console-report.json').exists())

    def test_console_inconsistent_evidence_does_not_replace_latest(self):
        store = self.store(); store.console_report(console_report())
        path = self.runtime / 'latest-console-report.json'; before = path.read_bytes()
        cases = []
        for section in ('procConsoles', 'active', 'bootConsole', 'service'):
            value = console_report(); value['console'][section]['state'] = 'unobserved'; cases.append(value)
        for section in ('console', 'uart'):
            value = console_report(); value['console']['nodes'][section]['state'] = 'missing'; cases.append(value)
        value = console_report(); value['console'].update(status='partial', reason='console_partial'); cases.append(value)
        value = console_report(); value['console'].update(status='error', reason='console_helper_unavailable'); cases.append(value)
        value = console_report(); value['console']['bootConsole']['state'] = 'ok'; cases.append(value)
        for value in cases:
            with self.assertRaises(ValueError): store.console_report(value)
            self.assertEqual(path.read_bytes(), before)
        self.assertFalse(any(p.name.startswith('.pending-') for p in self.runtime.iterdir()))

    def test_console_authentication_and_bounded_strict_transport(self):
        with running_server(self.runtime) as server:
            raw = M.encoded(console_report()); headers = {'Content-Type': 'application/json'}
            for extra in ({'Authorization': 'Bearer wrong'}, {'Host': 'other.local'},
                          {'Origin': 'http://localhost'}, {'Transfer-Encoding': 'chunked'}):
                self.assertEqual(request(server, 'POST', '/v1/console-report', raw, dict(headers, **extra))[0], 403)
            server.config['device'] = CONFIG['device']
            self.assertEqual(request(server, 'POST', '/v1/console-report', raw, headers)[0], 403)
            server.config['device'] = '127.0.0.1'
            common = ['POST /v1/console-report HTTP/1.1', 'Host: ' + server.authority,
                      'Authorization: Bearer ' + CONFIG['token'], 'Content-Type: application/json']
            for length in ('0', '4097'):
                self.assertEqual(raw_request(server, common + ['Content-Length: ' + length])[0], 413)
            self.assertEqual(raw_request(server, common + ['Content-Length: 2', 'Content-Length: 2'], b'{}')[0], 400)
            self.assertEqual(raw_request(server, common + ['Content-Length: 100'], b'{}', shutdown=True)[0], 400)
            self.assertEqual(raw_request(server, common + ['Host: ' + server.authority, 'Content-Length: 2'], b'{}')[0], 403)
            duplicate = raw.replace(b'"versionCode":53', b'"versionCode":53,"versionCode":53')
            secret = console_report(); secret['console']['reason'] = CONFIG['token']
            for value in (duplicate, b'{"schema":NaN}', b'{"schema":Infinity}', M.encoded(secret)):
                self.assertEqual(request(server, 'POST', '/v1/console-report', value, headers)[0], 400)
            self.assertEqual(request(server, 'POST', '/v1/console-report', raw, {'Content-Type': 'text/plain'})[0], 415)
            self.assertFalse((self.runtime / 'latest-console-report.json').exists())
            padded = raw + b' ' * (M.MAX_CONSOLE_REPORT - len(raw))
            self.assertEqual(request(server, 'POST', '/v1/console-report', padded, headers)[0], 200)

    def test_console_private_target_rejects_symlinks_and_hardlinks(self):
        store = self.store(); target = self.base / 'console-unrelated'
        target.write_bytes(b'keep'); target.chmod(0o600)
        path = self.runtime / 'latest-console-report.json'
        for hardlink in (False, True):
            if hardlink: os.link(target, path)
            else: path.symlink_to(target)
            with self.assertRaises((OSError, ValueError)): store.console_report(console_report())
            self.assertEqual(target.read_bytes(), b'keep'); path.unlink()
        self.assertFalse(any(p.name.startswith('.pending-') for p in self.runtime.iterdir()))


    def test_boot_snapshot_private_transport_replay_and_no_action(self):
        evidence = boot_readiness_report()
        with running_server(self.runtime) as server:
            for _ in range(2):
                with mock.patch.object(M, 'command', side_effect=AssertionError('snapshot executed command')):
                    code, _, raw = request(server, 'POST', '/v1/boot-readiness-report', M.encoded(evidence),
                                           {'Content-Type': 'application/json'})
                self.assertEqual((code, json.loads(raw)), (200, {'ok': True}))
            path = self.runtime / 'latest-boot-readiness-report.json'
            self.assertEqual(json.loads(path.read_bytes())['report'], evidence)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(request(server, path='/v1/boot-readiness-report')[0], 404)
            self.assertEqual(request(server, 'POST', '/v1/boot-readiness-start', b'{}',
                                     {'Content-Type': 'application/json'})[0], 404)
            self.assertNotIn('snapshot', server.store.status())

    def test_boot_snapshot_rejects_sensitive_or_noncanonical_text(self):
        bad_texts = {'cmdline': ['bootid=2 serial=secret\n', 'bootid=2 bootid=1\n', 'bootid=3\n',
                                'bootid=2\nmem=512M\n', ' bootid=2\n', 'bootid=2  mem=512M\n'],
                     'iomem': ['00000000-00000001 : serial-secret\n', '00000001-00000000 : other\n'],
                     'partitions': ['179 19 819200 private-secret\n', '0179 19 819200 mmcblk0p19\n',
                                    '179 19 819200 mmcblk0p19\n179 19 819200 mmcblk0p19\n'],
                     'mtd': ['mtd0: 00400000 00010000 "secret"\n'],
                     'mounts': ['/dev/block/mmcblk0p22 /data ext4 rw,secret=value 0 0\n',
                                '/dev/block/mmcblk0p22 /private ext4 rw 0 0\n']}
        for name, texts in bad_texts.items():
            for text in texts + ['text\x00\n', 'text\uac00\n', 'incomplete']:
                value = boot_readiness_report()
                value['snapshot']['files'][name].update(text=text, bytes=len(text))
                with self.subTest(name=name, text=text), self.assertRaises(ValueError):
                    M.validate_boot_readiness_report(value)

    def test_boot_snapshot_partial_fallback_and_inconsistent_fields(self):
        partial = boot_readiness_report()
        partial['snapshot'].update(status='partial', reason='snapshot_partial')
        partial['snapshot']['files']['mtd'] = {'status': 'absent', 'text': '', 'bytes': 0}
        M.validate_boot_readiness_report(partial)
        for reason in ('snapshot_preflight', 'snapshot_helper_unavailable', 'snapshot_attempt_interrupted'):
            failure = boot_readiness_report()
            failure['snapshot'].update(status='error', reason=reason)
            for row in failure['snapshot']['files'].values():
                row.update(status='unobserved', text='', bytes=0)
            M.validate_boot_readiness_report(failure)
        cases = []
        for field, value in [('schema', True), ('versionCode', 53), ('versionCode', True),
                             ('package', 'net.quber.afactorymode'), ('unknown', 'value')]:
            bad = boot_readiness_report(); bad[field] = value; cases.append(bad)
        for field, value in [('schema', True), ('status', 'partial'), ('reason', 'snapshot_start'), ('unknown', '')]:
            bad = boot_readiness_report(); bad['snapshot'][field] = value; cases.append(bad)
        for field, value in [('bytes', True), ('bytes', 0), ('status', 'unobserved'), ('unknown', '')]:
            bad = boot_readiness_report(); bad['snapshot']['files']['iomem'][field] = value; cases.append(bad)
        for bad in cases:
            with self.assertRaises(ValueError): M.validate_boot_readiness_report(bad)

    def test_boot_snapshot_authorization_size_and_private_target(self):
        with running_server(self.runtime) as server:
            raw = M.encoded(boot_readiness_report()); headers = {'Content-Type': 'application/json'}
            for extra in ({'Authorization': 'Bearer wrong'}, {'Origin': 'http://localhost'},
                          {'Host': 'other.local'}, {'Transfer-Encoding': 'chunked'}):
                self.assertEqual(request(server, 'POST', '/v1/boot-readiness-report', raw,
                                         dict(headers, **extra))[0], 403)
            self.assertEqual(request(server, 'POST', '/v1/boot-readiness-report', b' ' * 32769, headers)[0], 413)
            duplicate = raw.replace(b'"versionCode":54', b'"versionCode":54,"versionCode":54')
            self.assertEqual(request(server, 'POST', '/v1/boot-readiness-report', duplicate, headers)[0], 400)
            server.config['device'] = CONFIG['device']
            self.assertEqual(request(server, 'POST', '/v1/boot-readiness-report', raw, headers)[0], 403)
        store = self.store(); target = self.base / 'snapshot-unrelated'
        target.write_bytes(b'keep'); target.chmod(0o600)
        path = self.runtime / 'latest-boot-readiness-report.json'
        for hardlink in (False, True):
            if hardlink: os.link(target, path)
            else: path.symlink_to(target)
            with self.assertRaises((OSError, ValueError)): store.boot_readiness_report(boot_readiness_report())
            self.assertEqual(target.read_bytes(), b'keep'); path.unlink()

    def test_boot_snapshot_v55_schema_and_provenance_types(self):
        M.validate_boot_readiness_report(boot_readiness_v55_report())
        for field, wrong in [('schema', 1), ('versionCode', 54), ('schema', True)]:
            value = boot_readiness_v55_report(); value[field] = wrong
            with self.subTest(field=field, wrong=wrong), self.assertRaises(ValueError):
                M.validate_boot_readiness_report(value)
        for field, wrong in [('collectionId', 'a' * 31), ('collectionId', 'A' * 32),
                             ('collectionId', True), ('collectedAtUnixMs', True),
                             ('collectedAtUnixMs', 1.5), ('collectedAtUnixMs', -1),
                             ('collectedAtUnixMs', 253402300800000),
                             ('collectionUptimeMs', '0'), ('collectionUptimeMs', -1),
                             ('collectionUptimeMs', 9007199254740992),
                             ('bootContinuity', 'same_boot'), ('bootContinuity', True),
                             ('secret', 'not-allowed')]:
            value = boot_readiness_v55_report(); value['provenance'][field] = wrong
            with self.subTest(field=field, wrong=wrong), self.assertRaises(ValueError):
                M.validate_boot_readiness_report(value)
        value = boot_readiness_v55_report(); del value['provenance']['collectionId']
        with self.assertRaises(ValueError): M.validate_boot_readiness_report(value)

    def test_boot_snapshot_v55_replay_retains_first_receipt_and_unverified_time(self):
        store = self.store(); value = boot_readiness_v55_report()
        with mock.patch.object(M.time, 'time', side_effect=[1000, 2000, 900]):
            for _ in range(3): store.boot_readiness_report(value)
        saved = json.loads((self.runtime / 'latest-boot-readiness-report.json').read_bytes())
        self.assertEqual((saved['receivedAt'], saved['lastReceivedAt']), (1000, 2000))
        self.assertEqual(saved['report'], value)
        self.assertEqual(saved['freshness'], {'state': 'unknown', 'bootContinuity': 'unverified',
                                             'collectionTime': 'reported_attempt_start'})
        history = json.loads((self.runtime / 'boot-readiness-report-history.json').read_bytes())
        self.assertEqual(len(history['collections']), 1)
        self.assertNotIn('snapshot', M.encoded(history).decode())

    def test_boot_snapshot_collection_conflict_survives_intervening_collection(self):
        store = self.store(); first = boot_readiness_v55_report('a' * 32)
        with mock.patch.object(M.time, 'time', side_effect=[1000, 2000]):
            store.boot_readiness_report(first)
            store.boot_readiness_report(boot_readiness_v55_report('b' * 32))
        latest = self.runtime / 'latest-boot-readiness-report.json'
        history = self.runtime / 'boot-readiness-report-history.json'
        before = (latest.read_bytes(), history.read_bytes())
        changed = copy.deepcopy(first); changed['provenance']['collectionUptimeMs'] += 1
        with self.assertRaisesRegex(ValueError, 'collection conflict'): store.boot_readiness_report(changed)
        self.assertEqual((latest.read_bytes(), history.read_bytes()), before)
        with mock.patch.object(M.time, 'time', return_value=3000): store.boot_readiness_report(first)
        self.assertEqual(json.loads(latest.read_bytes())['receivedAt'], 1000)

    def test_boot_snapshot_legacy_migration_preserves_original_receipt(self):
        legacy = boot_readiness_report(); latest = self.runtime / 'latest-boot-readiness-report.json'
        latest.write_bytes(M.encoded({'receivedAt': 1000, 'report': legacy})); latest.chmod(0o600)
        store = self.store()
        with mock.patch.object(M.time, 'time', side_effect=[2000, 3000, 4000]):
            store.boot_readiness_report(legacy)
            store.boot_readiness_report(boot_readiness_v55_report())
            store.boot_readiness_report(legacy)
        saved = json.loads(latest.read_bytes())
        self.assertEqual((saved['receivedAt'], saved['lastReceivedAt']), (1000, 4000))
        self.assertEqual(saved['freshness'], {'state': 'unknown', 'bootContinuity': 'unverified',
                                             'collectionTime': 'unavailable'})

    def test_boot_snapshot_history_is_bounded_and_rotates_oldest_entry(self):
        store = self.store()
        for number in range(M.BOOT_READINESS_HISTORY_LIMIT):
            store.boot_readiness_report(boot_readiness_v55_report('%032x' % number))
        path = self.runtime / 'boot-readiness-report-history.json'
        self.assertLessEqual(len(path.read_bytes()), M.MAX_BOOT_READINESS_HISTORY)
        store.boot_readiness_report(boot_readiness_v55_report('f' * 32))
        saved_history = json.loads(path.read_bytes())
        self.assertLessEqual(len(path.read_bytes()), M.MAX_BOOT_READINESS_HISTORY)
        self.assertEqual(len(saved_history['collections']), M.BOOT_READINESS_HISTORY_LIMIT)
        keys = [entry['key'] for entry in saved_history['collections']]
        self.assertNotIn('v55:' + ('%032x' % 0), keys)
        self.assertEqual(keys[0], 'v55:' + ('%032x' % 1))
        self.assertEqual(keys[-1], 'v55:' + ('f' * 32))
        conflict = boot_readiness_v55_report('%032x' % 1); conflict['provenance']['collectedAtUnixMs'] += 1
        with self.assertRaisesRegex(ValueError, 'collection conflict'): store.boot_readiness_report(conflict)

    def test_boot_snapshot_history_rejects_linked_or_malformed_files(self):
        store = self.store(); path = self.runtime / 'boot-readiness-report-history.json'
        target = self.base / 'unrelated-history'; target.write_bytes(b'keep'); target.chmod(0o600)
        for hardlink in (False, True):
            if hardlink: os.link(target, path)
            else: path.symlink_to(target)
            with self.assertRaises((OSError, ValueError)): store.boot_readiness_report(boot_readiness_v55_report())
            self.assertEqual(target.read_bytes(), b'keep'); path.unlink()
        path.write_bytes(M.encoded({'schema': True, 'collections': []})); path.chmod(0o600)
        with self.assertRaises(ValueError): store.boot_readiness_report(boot_readiness_v55_report())
        self.assertFalse((self.runtime / 'latest-boot-readiness-report.json').exists())

    def test_boot_snapshot_history_commits_before_latest_for_retry(self):
        store = self.store(); real_write = M.write_file
        def fail_latest(parent, name, raw, replace=False):
            if name == 'latest-boot-readiness-report.json': raise OSError('synthetic failure')
            return real_write(parent, name, raw, replace)
        with mock.patch.object(M, 'write_file', side_effect=fail_latest), mock.patch.object(M.time, 'time', return_value=1000):
            with self.assertRaises(OSError): store.boot_readiness_report(boot_readiness_v55_report())
        with mock.patch.object(M.time, 'time', return_value=2000): store.boot_readiness_report(boot_readiness_v55_report())
        saved = json.loads((self.runtime / 'latest-boot-readiness-report.json').read_bytes())
        self.assertEqual((saved['receivedAt'], saved['lastReceivedAt']), (1000, 2000))

    def test_boot_snapshot_v55_http_replay_and_conflict_are_nonexecuting(self):
        value = boot_readiness_v55_report(); headers = {'Content-Type': 'application/json'}
        with running_server(self.runtime) as server, mock.patch.object(M, 'command', side_effect=AssertionError('command')):
            for _ in range(2):
                self.assertEqual(request(server, 'POST', '/v1/boot-readiness-report', M.encoded(value), headers)[0], 200)
            value['provenance']['collectionUptimeMs'] += 1
            self.assertEqual(request(server, 'POST', '/v1/boot-readiness-report', M.encoded(value), headers)[0], 400)

    def test_media_capabilities_transport_is_private_and_nonexecuting(self):
        value = media_capabilities_report()
        with running_server(self.runtime) as server, mock.patch.object(M, 'command', side_effect=AssertionError('command')):
            for _ in range(2):
                code, _, raw = request(server, 'POST', '/v1/media-capabilities-report', M.encoded(value),
                                       {'Content-Type': 'application/json'})
                self.assertEqual((code, json.loads(raw)), (200, {'ok': True}))
            self.assertEqual(request(server, path='/v1/media-capabilities-report')[0], 404)
            self.assertEqual(request(server, 'POST', '/v1/media-capabilities-start', b'{}',
                                     {'Content-Type': 'application/json'})[0], 404)
            self.assertNotIn('snapshot', server.store.status())
        latest = self.runtime / 'latest-media-capabilities-report.json'
        history = self.runtime / 'media-capabilities-report-history.json'
        self.assertEqual(json.loads(latest.read_bytes())['report'], value)
        for path in (latest, history): self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertFalse((self.runtime / 'latest-boot-readiness-report.json').exists())
        self.assertNotIn('snapshot', history.read_text())

    def test_media_capabilities_requires_exact_version_and_provenance(self):
        M.validate_media_capabilities_report(media_capabilities_report())
        for field, wrong in [('schema', True), ('schema', 2), ('versionCode', 55), ('versionCode', True),
                             ('package', 'net.quber.afactorymode'), ('unknown', 'secret')]:
            value = media_capabilities_report(); value[field] = wrong
            with self.subTest(field=field, wrong=wrong), self.assertRaises(ValueError):
                M.validate_media_capabilities_report(value)
        for field, wrong in [('collectionId', 'A' * 32), ('collectionId', 'a' * 31), ('collectionId', True),
                             ('collectedAtUnixMs', True), ('collectedAtUnixMs', -1), ('collectedAtUnixMs', 1.5),
                             ('collectedAtUnixMs', 253402300800000), ('collectionUptimeMs', -1),
                             ('collectionUptimeMs', '0'), ('collectionUptimeMs', 9007199254740992),
                             ('bootContinuity', 'same_boot'), ('account', 'secret')]:
            value = media_capabilities_report(); value['provenance'][field] = wrong
            with self.subTest(field=field, wrong=wrong), self.assertRaises(ValueError):
                M.validate_media_capabilities_report(value)

    def test_media_capabilities_rejects_private_fields_and_false_playback_claims(self):
        for path, field in [((), 'account'), (('environment',), 'serial'), (('packages',), 'accounts'),
                            (('drm',), 'deviceUniqueId'), (('drm', 'widevine'), 'keyRequest'),
                            (('drm', 'playready'), 'certificate')]:
            value = media_capabilities_report(); target = value['snapshot']
            for name in path: target = target[name]
            target[field] = 'secret'
            with self.subTest(path=path), self.assertRaises(ValueError): M.validate_media_capabilities_report(value)
        for wrong in [True, 0, 'false', None]:
            value = media_capabilities_report(); value['snapshot']['playbackVerified'] = wrong
            with self.subTest(wrong=wrong), self.assertRaises(ValueError): M.validate_media_capabilities_report(value)
        for key in ('sourceDir', 'signature', 'account'):
            value = media_capabilities_report(); value['snapshot']['packages']['entries'][0][key] = 'secret'
            with self.assertRaises(ValueError): M.validate_media_capabilities_report(value)

    def test_media_capabilities_package_codec_and_environment_bounds(self):
        changes = [
            (('environment',), 'api', True), (('environment',), 'api', 101),
            (('environment',), 'release', '5.1\nsecret'), (('environment',), 'model', 'secret\x00'),
            (('environment',), 'abis', ['armeabi'] * 2), (('environment',), 'abis', ['a', 'b', 'c', 'd', 'e']),
            (('environment',), 'state', 'unobserved'),
            (('packages',), 'scope', 'all_packages'), (('packages', 'entries', 0), 'name', 'private.account'),
            (('packages', 'entries', 0), 'versionCode', True), (('packages', 'entries', 0), 'versionCode', -1),
            (('packages', 'entries', 0), 'versionName', 'v' * 97),
            (('packages', 'entries', 0), 'enabled', 1), (('packages', 'entries', 0), 'launchIntent', 'true'),
            (('codecs', 'entries', 0), 'mime', 'application/private'),
            (('codecs', 'entries', 0), 'name', 'OMX.x\nsecret'),
            (('codecs', 'entries', 0), 'name', 'x' * 97),
        ]
        for path, field, wrong in changes:
            value = media_capabilities_report(); target = value['snapshot']
            for name in path: target = target[name]
            target[field] = wrong
            with self.subTest(path=path, field=field), self.assertRaises(ValueError):
                M.validate_media_capabilities_report(value)
        for section in ('packages', 'codecs'):
            value = media_capabilities_report(); entries = value['snapshot'][section]['entries']
            entries.append(copy.deepcopy(entries[0]))
            with self.assertRaises(ValueError): M.validate_media_capabilities_report(value)
        value = media_capabilities_report()
        value['snapshot']['codecs']['entries'] = [{'name': 'OMX.test%d' % i, 'mime': 'video/avc'} for i in range(33)]
        with self.assertRaises(ValueError): M.validate_media_capabilities_report(value)

    def test_media_capabilities_drm_states_are_metadata_not_playback(self):
        allowed = {('unobserved', 'unknown', 'unobserved'), ('error', 'unknown', 'unknown'),
                   ('error', 'yes', 'unknown'), ('ok', 'no', 'not_supported'),
                   ('ok', 'yes', 'L1'), ('ok', 'yes', 'L2'), ('ok', 'yes', 'L3')}
        for state in ('unobserved', 'error', 'ok'):
            for support in ('unknown', 'no', 'yes'):
                for level in ('unobserved', 'unknown', 'not_supported', 'L1', 'L2', 'L3'):
                    value = media_capabilities_report(); snap = value['snapshot']
                    snap['drm']['widevine'].update(state=state, supported=support, securityLevel=level)
                    if state != 'ok': snap.update(status='partial', reason='media_partial')
                    if (state, support, level) in allowed:
                        M.validate_media_capabilities_report(value)
                    else:
                        with self.assertRaises(ValueError): M.validate_media_capabilities_report(value)
        for state in ('unobserved', 'error', 'ok'):
            for support in ('unknown', 'no', 'yes'):
                value = media_capabilities_report(); snap = value['snapshot']
                snap['drm']['playready'].update(state=state, supported=support)
                if state != 'ok': snap.update(status='partial', reason='media_partial')
                if (state == 'ok') != (support == 'unknown'): M.validate_media_capabilities_report(value)
                else:
                    with self.assertRaises(ValueError): M.validate_media_capabilities_report(value)

    def test_media_capabilities_partial_interrupted_and_size_contract(self):
        for reason in ('media_preflight', 'media_helper_unavailable', 'media_attempt_interrupted'):
            M.validate_media_capabilities_report(media_capabilities_failure(reason))
        value = media_capabilities_report(); value['snapshot'].update(status='partial', reason='media_partial')
        with self.assertRaises(ValueError): M.validate_media_capabilities_report(value)
        value['snapshot']['codecs']['state'] = 'limit'; M.validate_media_capabilities_report(value)
        value = media_capabilities_failure(); value['snapshot']['environment']['state'] = 'error'
        with self.assertRaises(ValueError): M.validate_media_capabilities_report(value)
        value = media_capabilities_report(); size = len(M.encoded(value['snapshot']))
        with mock.patch.object(M, 'MAX_MEDIA_CAPABILITIES_SNAPSHOT', size):
            M.validate_media_capabilities_report(value)
        with mock.patch.object(M, 'MAX_MEDIA_CAPABILITIES_SNAPSHOT', size - 1):
            with self.assertRaises(ValueError): M.validate_media_capabilities_report(value)

    def test_media_capabilities_authorization_canonical_json_and_limits(self):
        raw = M.encoded(media_capabilities_report()); headers = {'Content-Type': 'application/json'}
        with running_server(self.runtime) as server:
            for extra in ({'Authorization': 'Bearer wrong'}, {'Origin': 'http://localhost'},
                          {'Host': 'other.local'}, {'Transfer-Encoding': 'chunked'}):
                self.assertEqual(request(server, 'POST', '/v1/media-capabilities-report', raw,
                                         dict(headers, **extra))[0], 403)
            self.assertEqual(request(server, 'POST', '/v1/media-capabilities-report', b' ' * 32769, headers)[0], 413)
            duplicate = raw.replace(b'"versionCode":56', b'"versionCode":56,"versionCode":56')
            self.assertEqual(request(server, 'POST', '/v1/media-capabilities-report', duplicate, headers)[0], 400)
            server.config['device'] = CONFIG['device']
            self.assertEqual(request(server, 'POST', '/v1/media-capabilities-report', raw, headers)[0], 403)
        self.assertFalse((self.runtime / 'latest-media-capabilities-report.json').exists())

    def test_media_capabilities_replay_keeps_first_receipt_across_store_restart(self):
        value = media_capabilities_report()
        with mock.patch.object(M.time, 'time', side_effect=[1000, 2000, 900]):
            for _ in range(3): self.store().media_capabilities_report(value)
        saved = json.loads((self.runtime / 'latest-media-capabilities-report.json').read_bytes())
        self.assertEqual((saved['receivedAt'], saved['lastReceivedAt']), (1000, 2000))
        self.assertEqual(saved['report'], value)
        self.assertEqual(saved['freshness'], {'state': 'unknown', 'bootContinuity': 'unverified',
                                             'collectionTime': 'reported_attempt_start'})
        self.assertEqual(len(json.loads((self.runtime / 'media-capabilities-report-history.json').read_bytes())['collections']), 1)

    def test_media_capabilities_collection_conflict_after_intervening_record(self):
        store = self.store(); first = media_capabilities_report('a' * 32)
        with mock.patch.object(M.time, 'time', side_effect=[1000, 2000]):
            store.media_capabilities_report(first)
            store.media_capabilities_report(media_capabilities_report('b' * 32))
        latest = self.runtime / 'latest-media-capabilities-report.json'
        history = self.runtime / 'media-capabilities-report-history.json'
        before = (latest.read_bytes(), history.read_bytes())
        changed = copy.deepcopy(first); changed['snapshot']['packages']['entries'][0]['versionCode'] += 1
        with self.assertRaisesRegex(ValueError, 'collection conflict'): store.media_capabilities_report(changed)
        self.assertEqual((latest.read_bytes(), history.read_bytes()), before)
        with mock.patch.object(M.time, 'time', return_value=3000): store.media_capabilities_report(first)
        self.assertEqual(json.loads(latest.read_bytes())['receivedAt'], 1000)

    def test_media_capabilities_history_full_rotates_oldest_and_keeps_retained_immutable_ids(self):
        store = self.store()
        for number in range(M.MEDIA_CAPABILITIES_HISTORY_LIMIT):
            store.media_capabilities_report(media_capabilities_report('%032x' % number))
        path = self.runtime / 'media-capabilities-report-history.json'
        self.assertLessEqual(len(path.read_bytes()), M.MAX_MEDIA_CAPABILITIES_HISTORY)
        store.media_capabilities_report(media_capabilities_report('f' * 32))
        saved_history = json.loads(path.read_bytes())
        self.assertLessEqual(len(path.read_bytes()), M.MAX_MEDIA_CAPABILITIES_HISTORY)
        self.assertEqual(len(saved_history['collections']), M.MEDIA_CAPABILITIES_HISTORY_LIMIT)
        keys = [entry['key'] for entry in saved_history['collections']]
        self.assertNotIn('v56:' + ('%032x' % 0), keys)
        self.assertEqual(keys[0], 'v56:' + ('%032x' % 1))
        self.assertEqual(keys[-1], 'v56:' + ('f' * 32))
        changed = media_capabilities_report('%032x' % 1); changed['provenance']['collectionUptimeMs'] += 1
        with self.assertRaisesRegex(ValueError, 'collection conflict'): store.media_capabilities_report(changed)

    def test_media_capabilities_store_refuses_links_and_malformed_history(self):
        store = self.store(); target = self.base / 'media-unrelated'
        target.write_bytes(b'keep'); target.chmod(0o600)
        for name in ('latest-media-capabilities-report.json', 'media-capabilities-report-history.json'):
            path = self.runtime / name
            for hardlink in (False, True):
                if hardlink: os.link(target, path)
                else: path.symlink_to(target)
                with self.assertRaises((OSError, ValueError)): store.media_capabilities_report(media_capabilities_report())
                self.assertEqual(target.read_bytes(), b'keep'); path.unlink()
        history = self.runtime / 'media-capabilities-report-history.json'
        history.write_bytes(M.encoded({'schema': True, 'collections': []})); history.chmod(0o600)
        with self.assertRaises(ValueError): store.media_capabilities_report(media_capabilities_report())
        self.assertFalse((self.runtime / 'latest-media-capabilities-report.json').exists())

    def test_media_capabilities_history_is_committed_before_latest(self):
        store = self.store(); real_write = M.write_file
        def fail_latest(parent, name, raw, replace=False):
            if name == 'latest-media-capabilities-report.json': raise OSError('synthetic failure')
            return real_write(parent, name, raw, replace)
        with mock.patch.object(M, 'write_file', side_effect=fail_latest), mock.patch.object(M.time, 'time', return_value=1000):
            with self.assertRaises(OSError): store.media_capabilities_report(media_capabilities_report())
        with mock.patch.object(M.time, 'time', return_value=2000): store.media_capabilities_report(media_capabilities_report())
        saved = json.loads((self.runtime / 'latest-media-capabilities-report.json').read_bytes())
        self.assertEqual((saved['receivedAt'], saved['lastReceivedAt']), (1000, 2000))

    def test_media_capabilities_history_is_separate_from_boot_readiness(self):
        store = self.store(); value = boot_readiness_v55_report('c' * 32)
        store.boot_readiness_report(value)
        boot = self.runtime / 'latest-boot-readiness-report.json'
        history = self.runtime / 'boot-readiness-report-history.json'
        before = (boot.read_bytes(), history.read_bytes())
        store.media_capabilities_report(media_capabilities_report('c' * 32))
        self.assertEqual((boot.read_bytes(), history.read_bytes()), before)
        self.assertEqual(json.loads((self.runtime / 'media-capabilities-report-history.json').read_bytes())['collections'][0]['key'], 'v56:' + 'c' * 32)

    def test_return_home_voice_internal_ha_poll_ack_and_cli(self):
        self.assertTrue(M.matches_voice_return_command('홈패널로 복귀'))
        self.assertTrue(M.matches_voice_return_command('기가지니, 홈 패널로 복귀해줘'))
        self.assertFalse(M.matches_voice_return_command('홈패널로 복귀하는 방법'))
        self.assertFalse(M.matches_voice_return_command('홈패널로 복귀\x00'))
        with running_server(self.runtime) as server:
            headers = {'Content-Type': 'application/json'}
            ha_token = server.store.ha_return_token()
            ha_headers = {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + ha_token}
            self.assertNotEqual(ha_token, M.load_config(self.runtime)['token'])
            self.assertEqual(request(server, 'GET', '/v1/return-home')[0], 204)
            code, _, raw = request(server, 'POST', '/internal/return-home',
                                   M.encoded({'source': 'web'}),
                                   {'Content-Type': 'application/json', 'Authorization': 'not-needed'})
            self.assertEqual(code, 200)
            req_id = json.loads(raw)['id']
            code, _, raw = request(server, 'GET', '/v1/return-home')
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(raw)['id'], req_id)
            self.assertEqual(request(server, 'POST', '/v1/return-home/ack',
                                     M.encoded({'schema': 1, 'id': req_id}), headers)[0], 200)
            self.assertEqual(request(server, 'GET', '/v1/return-home')[0], 204)
            code, _, _ = request(server, 'POST', '/v1/return-home',
                                 M.encoded({'source': 'voice', 'command': '홈패널로 복귀'}), ha_headers)
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(request(server, 'GET', '/v1/return-home')[2])['source'], 'voice')
            self.assertEqual(request(server, 'POST', '/v1/return-home',
                                     M.encoded({'command': '잘못된 명령'}), ha_headers)[0], 400)
            self.assertEqual(request(server, 'POST', '/v1/return-home', b'{}', headers)[0], 403)
        self.assertEqual(M.main(['--runtime', str(self.runtime), 'return-home', '--command', '홈패널로 복귀']), 0)
        self.assertEqual(M.main(['--runtime', str(self.runtime), 'return-home', '--command', '다른 명령']), 1)

    def test_serve_lifetime_allows_zero_unlimited_and_long_daemon_bounds(self):
        for invalid in ('-1', str(M.MAX_SERVER_LIFETIME + 1)):
            self.assertEqual(M.main(['--runtime', str(self.runtime), 'serve', '--lifetime', invalid]), 1)
        fake_server = mock.MagicMock()
        with mock.patch.object(M, 'MaintenanceServer', return_value=fake_server), \
                mock.patch.object(M.signal, 'signal'), \
                mock.patch.object(M.threading, 'Timer') as timer_cls:
            self.assertEqual(M.main(['--runtime', str(self.runtime), 'serve', '--lifetime', '0']), 0)
            timer_cls.assert_not_called()
            self.assertEqual(M.main(['--runtime', str(self.runtime), 'serve', '--lifetime', str(M.MAX_SERVER_LIFETIME)]), 0)
            timer_cls.assert_called_once_with(M.MAX_SERVER_LIFETIME, fake_server.stop)


if __name__ == '__main__':
    unittest.main()
