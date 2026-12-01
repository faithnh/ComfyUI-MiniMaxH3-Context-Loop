#!/usr/bin/env python3
"""intermediates_in_ram: real save, resume and assembly through junctions.

CPU only, Windows only. A temporary folder stands in for the RAM disk.
"""
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import _upscale_chain_unit_test as harness

torch = harness.torch
package, chain, _ = harness.load_package()
nodes = __import__("sys").modules[package.__name__ + ".nodes"]
ram_storage = chain.ram_storage
import comfy.nested_tensor


def make_plan(run_name):
    policy = chain.MiniMaxH3GenerationProfile().build()[0]
    policy = chain.MiniMaxH3AdvancedPolicy().apply(policy, "drift_av")[0]
    return chain._normalize_plan(
        json.dumps({"shots": [{"id": "one", "prompt": "A quiet room.", "length": 124},
                              {"id": "two", "prompt": "The room continues.", "length": 124}]}),
        run_name, 64, 64, 39, "video", "head", "disabled",
        "generated_audio", 39, 1., 20, 42, 18, "cpu-test", 0, "drift_control_av", policy)


@unittest.skipUnless(os.name == "nt", "junctions are Windows only")
class RamStorageTest(unittest.TestCase):
    def setUp(self):
        original = harness.folder_paths.output_directory
        self.addCleanup(setattr, harness.folder_paths, "output_directory", original)
        self.base = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.base)
        self.output, self.ram = self.base / "output", self.base / "ram"
        self.output.mkdir()
        self.ram.mkdir()
        harness.folder_paths.output_directory = str(self.output)

    def save(self, plan, index, **options):
        state = chain._initial_state(plan, 1) if index == 1 else chain._load_resume_state(plan, index)
        images, sound, *_ = nodes.MiniMaxH3LoopTrim().trim(
            torch.zeros(124, 64, 64, 3), 0 if index == 1 else 39,
            {"waveform": torch.full((1, 2, 124000), .1 * index), "sample_rate": 24000},
            state=state)
        latent = {"samples": comfy.nested_tensor.NestedTensor(
            (torch.rand(1, 24, 37, 4, 4), torch.rand(1, 32, 2, 207)))}
        return chain.MiniMaxH3ChainSegmentSave().save(
            state, images, latent, sound, **options)["result"][0]

    def assemble(self, segments, plan):
        selection = json.dumps({"run_name": plan["run_name"], "lineage": [
            {"scene": item["index"], "revision": item["revision"]} for item in segments]})
        manifest = chain.MiniMaxH3ChainCheckpointManager().passthrough(selection)[0]
        with patch.object(chain, "_publish_final_review_preview"):
            return chain.MiniMaxH3ChainAssemble().assemble(manifest, "generated", "final", 256)

    def ram_files(self):
        return [path for path in self.ram.rglob("*") if path.is_file()]

    def test_save_resume_assemble_and_delete(self):
        plan = make_plan("ram_test")
        options = {"intermediates_in_ram": True, "ram_disk_path": str(self.ram)}
        first = self.save(plan, 1, **options)
        second = self.save(plan, 2, **options)
        for segment in (first, second):
            for key in ("segment", "checkpoint"):
                self.assertTrue(segment[key].startswith("h3_chains/ram_test/"), segment[key])
                self.assertTrue(ram_storage._target(os.path.dirname(
                    chain._absolute_output_path(segment[key]))))
        self.assertEqual(len([p for p in self.ram_files() if p.suffix == ".safetensors"]), 2)

        output = self.assemble([first, second], plan)
        final = Path(output["result"][0])
        self.assertTrue(final.is_file())
        self.assertTrue(final.is_relative_to(self.output))
        self.assertIn("RAM intermediates deleted", output["ui"]["text"][0])
        self.assertEqual(self.ram_files(), [])
        self.assertTrue(final.is_file())

    def test_retake_listing_and_reboot(self):
        plan = make_plan("retake_test")
        options = {"intermediates_in_ram": True, "ram_disk_path": str(self.ram)}
        self.save(plan, 1, **options)
        old = self.save(plan, 2, **options)
        new = self.save(plan, 2, **options)
        self.assertNotEqual(old["revision"], new["revision"])
        graph = json.dumps(chain.CheckpointGraphManager(str(self.output)).graph(
            plan["run_name"]), default=str)
        self.assertIn(old["revision"], graph)
        self.assertIn(new["revision"], graph)
        self.assertTrue(chain._saved_checkpoint_listing(plan["run_name"])["checkpoints"])

        # A reboot empties the RAM disk and leaves dangling junctions.
        shutil.rmtree(self.ram)
        self.ram.mkdir()
        self.save(plan, 1, **options)
        self.assertEqual(len([p for p in self.ram_files() if p.suffix == ".safetensors"]), 1)

    def test_off_keeps_files_on_disk(self):
        plan = make_plan("disk_test")
        segments = [self.save(plan, 1), self.save(plan, 2)]
        output = self.assemble(segments, plan)
        self.assertNotIn("RAM", output["ui"]["text"][0])
        self.assertTrue(all(Path(chain._absolute_output_path(s["checkpoint"])).is_file()
                            for s in segments))
        self.assertEqual(self.ram_files(), [])

    def test_existing_project_and_missing_ram_disk_are_rejected(self):
        plan = make_plan("existing_test")
        self.save(plan, 1)
        with self.assertRaisesRegex(ValueError, "needs a new project"):
            self.save(plan, 1, intermediates_in_ram=True, ram_disk_path=str(self.ram))
        with self.assertRaisesRegex(ValueError, "does not exist"):
            self.save(make_plan("missing_test"), 1, intermediates_in_ram=True,
                      ram_disk_path=str(self.base / "absent"))

    def test_other_links_still_escape(self):
        import _winapi
        outside = self.base / "outside"
        outside.mkdir()
        _winapi.CreateJunction(str(outside), str(self.output / "link"))
        with self.assertRaisesRegex(ValueError, "escapes"):
            chain._absolute_output_path("link/file")


if __name__ == "__main__":
    unittest.main(argv=[__file__])
