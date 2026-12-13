import copy
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest import mock

SPEC = importlib.util.spec_from_file_location('tv16_preflight', Path(__file__).with_name('preflight.py'))
CHECK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECK)


class PreparationTests(unittest.TestCase):
    def setUp(self):
        project = {'path': 'build/make', 'name': 'LineageOS/android_build', 'commit': 'b' * 40,
                   'url': 'https://github.com/LineageOS/android_build.git', 'revision': 'refs/heads/lineage-23.2'}
        document = {'path': 'default.xml', 'local_path': 'manifests/default.xml', 'sha256': 'c' * 64, 'bytes': 100}
        self.plan = {'manifest_commit': 'a' * 40, 'manifest_project_count': 2,
                     'branch': 'lineage-23.2', 'android_baseline': '16',
                     'manifest_documents': [document], 'selected_projects': [project],
                     'selected_reference_file_count': 1, 'source_reference_paths': ['refs/config.mk']}
        rows = {'build/make': {key: project[key] for key in ('path', 'name', 'url', 'revision')},
                'frameworks/av': {'path': 'frameworks/av', 'name': 'platform/frameworks/av',
                                  'url': 'https://android.googlesource.com/platform/frameworks/av',
                                  'revision': 'refs/tags/android-16.0.0_r4'}}
        self.manifest = {'projects': copy.deepcopy(rows), 'documents': [document]}
        self.lock = {'manifest_commit': 'a' * 40, 'full_source_locked': True,
                     'manifest_documents': [document], 'projects': copy.deepcopy(rows)}
        for row in self.lock['projects'].values():
            row.update(status='resolved', commit='b' * 40)
        self.index = {'manifest_commit': 'a' * 40, 'branch': 'lineage-23.2', 'android': '16',
                      'manifest_documents': [document], 'selected_projects': [copy.deepcopy(project)],
                      'files': [{'path': 'refs/config.mk', 'project_path': 'build/make',
                                 'repository': project['name'], 'commit': project['commit'],
                                 'repository_path': 'core/config.mk',
                                 'url': 'https://github.com/LineageOS/android_build/blob/' + 'b' * 40 + '/core/config.mk'}]}
        self.contract = {'lineage_branch': 'lineage-23.2', 'android_version': 16,
                         'source_commits': {'LineageOS/android_build': 'b' * 40}}

    def review_lock(self):
        return CHECK.review_lock(self.lock, self.plan, self.manifest)

    def test_resolved_metadata_is_not_source_checkout(self):
        result = self.review_lock()
        self.assertTrue(result['complete'])
        self.assertNotIn('build_ready', result)

    def test_false_completion_is_rejected(self):
        self.lock['projects']['build/make']['status'] = 'pending'
        with self.assertRaisesRegex(ValueError, 'completion'):
            self.review_lock()

    def test_changed_reference_commit_rejected(self):
        self.lock['projects']['build/make']['commit'] = 'c' * 40
        with self.assertRaisesRegex(ValueError, 'reference'):
            self.review_lock()

    def test_android9_manifest_rejected(self):
        self.lock['manifest_commit'] = 'd' * 40
        with self.assertRaisesRegex(ValueError, 'another release'):
            self.review_lock()

    def test_unselected_project_wrong_android_tag_rejected(self):
        self.lock['projects']['frameworks/av']['revision'] = 'refs/tags/android-15.0.0_r1'
        self.lock['projects']['frameworks/av']['commit'] = 'e' * 40
        with self.assertRaisesRegex(ValueError, 'identity'):
            self.review_lock()

    def test_same_count_different_project_set_rejected(self):
        row = self.lock['projects'].pop('frameworks/av')
        row['path'] = 'frameworks/other'
        self.lock['projects'][row['path']] = row
        with self.assertRaisesRegex(ValueError, 'set'):
            self.review_lock()

    def test_wrong_repository_url_rejected(self):
        self.lock['projects']['frameworks/av']['url'] = 'https://github.com/LineageOS/android_frameworks_av.git'
        with self.assertRaisesRegex(ValueError, 'identity'):
            self.review_lock()

    def test_lock_document_provenance_rejected(self):
        self.lock['manifest_documents'] = []
        with self.assertRaisesRegex(ValueError, 'document provenance'):
            self.review_lock()

    def test_matching_reference_contract_passes(self):
        CHECK.review_reference_contract(self.index, self.plan, self.contract)

    def test_updated_plan_and_lock_cannot_reuse_old_reference_index(self):
        self.plan['selected_projects'][0]['commit'] = 'e' * 40
        self.lock['projects']['build/make']['commit'] = 'e' * 40
        self.review_lock()
        with self.assertRaisesRegex(ValueError, 'index selected commit'):
            CHECK.review_reference_contract(self.index, self.plan, self.contract)

    def test_updated_reference_index_cannot_reuse_old_file_commit(self):
        self.plan['selected_projects'][0]['commit'] = 'e' * 40
        self.index['selected_projects'][0]['commit'] = 'e' * 40
        with self.assertRaisesRegex(ValueError, 'file source commit'):
            CHECK.review_reference_contract(self.index, self.plan, self.contract)

    def test_updated_sources_cannot_reuse_old_product_contract(self):
        self.plan['selected_projects'][0]['commit'] = 'e' * 40
        self.index['selected_projects'][0]['commit'] = 'e' * 40
        self.index['files'][0]['commit'] = 'e' * 40
        self.index['files'][0]['url'] = self.index['files'][0]['url'].replace('b' * 40, 'e' * 40)
        with self.assertRaisesRegex(ValueError, 'contract source commit'):
            CHECK.review_reference_contract(self.index, self.plan, self.contract)

    def test_pinned_manifest_reparse_never_downloads_includes(self):
        raw = b'''<manifest><remote name="github" fetch=".."/>
          <default remote="github" revision="refs/heads/lineage-23.2"/>
          <contactinfo bugurl="go/repo-bug"/><include name="snippets/lineage.xml"/></manifest>'''
        child = b'<manifest><project name="LineageOS/android_build" path="build/make"/></manifest>'
        documents = {'default.xml': raw, 'snippets/lineage.xml': child}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            rows = []
            for name, data in documents.items():
                path = root / 'manifests' / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                rows.append({'path': name, 'local_path': str(path.relative_to(root)),
                             'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)})
            pins = {'manifest_commit': 'a' * 40, 'manifest_sha256': rows[0]['sha256'],
                    'documents': {row['path']: row['sha256'] for row in rows}}
            plan = {'source_profile': 'lineage-23.2', 'branch': 'lineage-23.2',
                    'manifest_commit': 'a' * 40, 'manifest_sha256': rows[0]['sha256'],
                    'manifest_documents': rows, 'manifest_snapshot': 'manifests/default.xml',
                    'manifest_project_count': 1}
            with mock.patch.dict(CHECK.SOURCE.PROFILES, {'lineage-23.2': pins}), \
                    mock.patch.object(CHECK.SOURCE, 'download_manifest', side_effect=AssertionError('network')):
                result = CHECK.review_manifest(root, plan)
                self.assertEqual(set(result['projects']), {'build/make'})
                self.assertTrue(result['documents'][0]['contactinfo_ignored_for_reference_and_metadata'])
                rows[0]['sha256'] = 'f' * 64
                with self.assertRaisesRegex(ValueError, 'document hash'):
                    CHECK.review_manifest(root, plan)

    def test_missing_required_workload_rejected(self):
        profile = {'user_required_experiences': [{'id': name} for name in CHECK.REQUIRED],
                   'acceptance': {'required_workloads': list(CHECK.REQUIRED - {'speech_recognition'})}}
        with self.assertRaisesRegex(ValueError, 'acceptance'):
            CHECK.review_requirements(profile, {}, {})

    def test_changed_reference_bytes_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            (root / 'source.mk').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'changed'):
                CHECK.verified_file(root, {'path': 'source.mk', 'bytes': 7, 'sha256': 'f' * 64})

    def test_evidence_cannot_leave_workspace(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            with self.assertRaises(ValueError):
                CHECK.local_file(root, '../outside.json')
            (root / 'target').write_text('{}')
            (root / 'redirect').symlink_to(root / 'target')
            with self.assertRaisesRegex(ValueError, 'redirected'):
                CHECK.local_file(root, 'redirect')


if __name__ == '__main__':
    unittest.main()
