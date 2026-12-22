"""Check the actual per-project entry points without deploying or exporting anything."""
import hashlib,json,os,sys,runpy,tempfile,tomllib,unittest,zipfile
from pathlib import Path
from unittest.mock import patch

SDK=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(SDK/"tools"),str(SDK)]
from build import APPS
import build
import original_projects as orig
import index_projects
import entries

ROOT=SDK.parents[1]
APPS_ROOT=ROOT/"apps"
DESK=ROOT/"desktop/PineaDesk"

class Layout(unittest.TestCase):
    def test_all_crates_resolve_the_same_sdk(self):
        cargo=tomllib.loads((ROOT/"Cargo.toml").read_text("utf8"))["workspace"]
        members={p for glob in cargo["members"] for p in ROOT.glob(glob) if p.is_dir()}
        self.assertEqual(members,{SDK,*(APPS_ROOT/name for name in APPS)})
        self.assertEqual(build.ROOT,ROOT)
        self.assertEqual(orig.PROJECTS,APPS_ROOT)
        self.assertEqual(orig.BACKUP,entries.backup16.DEST)
        for name in APPS:
            folder=APPS_ROOT/name
            with self.subTest(name=name):
                cargo=tomllib.loads((folder/"Cargo.toml").read_text("utf8"))
                project=tomllib.loads((folder/"project.toml").read_text("utf8"))
                self.assertEqual(cargo["package"]["name"],"pinea-"+name.replace("_","-"))
                self.assertEqual((folder/cargo["dependencies"]["pinea-sdk"]["path"]).resolve(),SDK)
                self.assertEqual((folder/project["rust"]["sdk"]).resolve(),SDK)
                self.assertEqual(project["backup"]["manifest_sha256"],orig.MANIFEST_SHA)

    def test_native_host_is_built_once_for_the_shared_sdk(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(build,"compile_apps"), patch.object(build,"build_shared_host") as host:
            out=Path(tmp)
            build.build_apps(["settings"],test=True,output=out)
            host.assert_not_called()
            build.build_apps(APPS[::-1],test=True,output=out)
            host.assert_called_once_with(True,out)

    def test_stage_refuses_missing_or_non_host_library(self):
        import assemble
        if not (ROOT/build.HOST_DIR/"libpinea_host59.so").exists() or not (
                ROOT/"agent/MiniCPM_Go/build/harness45/libgo_harness.so").exists():
            self.skipTest("build the ARM64 host and MiniCPM harness to test native staging")
        with tempfile.TemporaryDirectory() as tmp:
            stage=Path(tmp)
            sources=assemble.sdk_sources(SDK/"app")
            for src in sources:
                if src.name!="libpinea_host59.so":
                    (stage/src.name).write_bytes(src.read_bytes())
            with self.assertRaisesRegex(ValueError,"native59"):
                assemble.sdk_sources(stage,staged=True)
            host=stage/"libpinea_host59.so"
            host.write_bytes((stage/"libgo_harness.so").read_bytes())
            with self.assertRaisesRegex(ValueError,"page host"):
                assemble.sdk_sources(stage,staged=True)
            host.write_bytes((ROOT/build.HOST_DIR/host.name).read_bytes())
            self.assertEqual([p.name for p in sources],
                             [p.name for p in assemble.sdk_sources(stage,staged=True)])

    def test_check_compares_every_build_artifact_without_replacing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            members=("frameworks/PineaSDK/build/tests","apps/camera/build/libapp.so",
                     "apps/camera/build/tests","apps/camera/build/camera.zip")
            def populate(folder):
                for member in members:
                    file=folder/member
                    file.parent.mkdir(exist_ok=True,parents=True)
                    file.write_bytes(b"same")
            def fake_build(names,release,test,packages,*,output):
                self.assertEqual((names,release,test,packages),(["camera"],False,True,True))
                self.assertNotEqual(root.resolve(),output.resolve())
                populate(output)
            populate(root)
            with patch.object(build,"ROOT",root), patch.object(build,"build_apps",side_effect=fake_build):
                build.check_apps(["camera"])
                (root/members[0]).unlink()
                (root/members[3]).write_bytes(b"stale")
                with self.assertRaises(SystemExit) as failure:build.check_apps(["camera"])
                self.assertIn(str(Path(members[0])),str(failure.exception))
                self.assertIn(str(Path(members[3])),str(failure.exception))
                self.assertFalse((root/members[0]).exists())
                self.assertEqual((root/members[3]).read_bytes(),b"stale")

    def test_duplicate_arguments_do_not_start_concurrent_writers(self):
        with patch.object(sys,"argv",["build.py","camera","camera","photos","--bundle"]), \
             patch.object(build,"build_apps") as run:
            build.main()
        run.assert_called_once_with(["camera","photos"],False,False,True)

    def test_commands_target_one_project(self):
        for name in sorted(orig.LABELS):
            root=APPS_ROOT/name
            with self.subTest(name=name),patch.object(orig,"main") as verify,patch.object(sys,"argv",["build.py","--verify"]):
                runpy.run_path(str(root/"build.py"),run_name="__main__")
                verify.assert_called_once_with(name,root)

    def test_isolated_bundles(self):
        built=[name for name in APPS if (APPS_ROOT/name/"build"/(name+".zip")).exists()]
        if not built:
            self.skipTest("build --bundle to check ARM64 ZIP contents")
        for name in built:
            root=APPS_ROOT/name
            with self.subTest(name=name),zipfile.ZipFile(root/"build"/(name+".zip")) as z:
                public={"libapp.so":root/"build/libapp.so",**{p.name:p for p in (root/"app").glob("*.py") if p.name.endswith("_adapter.py") or p.name=="settings_wireless.py"}}
                self.assertEqual(set(z.namelist()),{"bundle.json",*public})
                head=json.loads(z.read("bundle.json"))
                self.assertEqual(head["application"],name)
                self.assertEqual(head["abi"],16)
                self.assertEqual(set(head["files"]),set(public))
                for key,p in public.items():
                    raw=z.read(key)
                    self.assertEqual(raw,p.read_bytes())
                    self.assertEqual(hashlib.sha256(raw).hexdigest(),head["files"][key])

    def test_entries(self):
        sys.path.insert(0,str(DESK/"app"))
        import session
        self.assertEqual(set(entries.ELIGIBLE),session.SDK_REPLACED)
        self.assertEqual(set(entries.NATIVE_MODES),set(session.SDK_NATIVE))
        for name in set(entries.ELIGIBLE)|set(entries.NATIVE_MODES)|{"benchmark","imu_ahrs","scan_qrcode","yoloworld"}:
            content=(APPS_ROOT/name/"app/main.py").read_bytes()
            if name in session.SDK_NATIVE:
                self.assertTrue(content.startswith(b"#!/usr/local/bin/python3 -IB\n"))
                self.assertEqual(hashlib.sha256(content).hexdigest(),session.SDK_EXEC)
            else:
                self.assertEqual(hashlib.sha256(content).hexdigest(),session.SDK_ENTRY)

    def test_port_identifiers_match_pinned_index(self):
        sys.path.insert(0,str(DESK/"app"))
        import session
        if not entries.backup16.DEST.exists() and not os.environ.get("PINEA_BACKUP_ROOT"):
            self.skipTest("set PINEA_BACKUP_ROOT to check the private manifest")
        raw=(entries.backup16.DEST/"manifest.json").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),entries.PIN)
        files=json.loads(raw)["files"]
        for name,sha in session.SDK_NATIVE.items():
            self.assertEqual(files[f"maixapp/apps/{name}/{name}"],sha)
        prefix="maixapp/apps/benchmark/"
        bundle={k[len(prefix):] for k in files if k.startswith(prefix+"benchmarks/") and k.endswith((".py",".pyc"))}
        self.assertEqual(bundle,set(entries.EXTRAS["benchmark"]))

    def test_pinyin_index(self):
        import pinyin_index
        self.assertEqual(pinyin_index.INDEX.read_text("utf8"),pinyin_index.render())
        for line in (SDK/"src/ime/phrases.txt").read_text("utf8").splitlines():
            key,digits,words=line.split()
            self.assertEqual(digits,key.translate(pinyin_index.KEYPAD))

    def test_index(self):
        doc=index_projects.index()
        self.assertEqual(doc,(APPS_ROOT/"README.md").read_text("utf8"))
        for name in orig.LABELS:
            self.assertIn("("+name+"/README.md)",doc)

if __name__=="__main__":unittest.main()
