"""Offline tests for the web UI admin backend (no MLX, no network)."""

from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path

from ozek.admin.config_store import (
    ConfigStore,
    dump_yaml,
    leading_comments,
    models_dir_for,
    parse_text,
    validate,
)
from ozek.admin.defaults import memory_fit, slugify, suggest_conversion, suggest_preset
from ozek.admin.hub import parse_repo_ref, plan_files
from ozek.admin.jobs import convert_cmd
from ozek.admin.models import delete_local, inspect_dir, kv_bytes_per_token, quant_info
from ozek.config import bundled_example_path, load_config, user_config_path

GB = 1024**3


def _write_safetensors(path: Path, fmt: str) -> None:
    header = json.dumps({"__metadata__": {"format": fmt}}).encode()
    path.write_bytes(struct.pack("<Q", len(header)) + header)


class TestHubRefs(unittest.TestCase):
    def test_parse_variants(self) -> None:
        self.assertEqual(parse_repo_ref("org/name"), ("org/name", None))
        self.assertEqual(parse_repo_ref("https://huggingface.co/org/name"), ("org/name", None))
        self.assertEqual(parse_repo_ref("hf.co/org/name/"), ("org/name", None))
        self.assertEqual(
            parse_repo_ref("https://huggingface.co/org/name/tree/v1.0?x=1"), ("org/name", "v1.0")
        )
        self.assertEqual(
            parse_repo_ref("https://huggingface.co/org/name/blob/main/config.json"), ("org/name", "main")
        )

    def test_parse_rejects(self) -> None:
        for bad in ("", "justname", "https://example.com", "a b/c"):
            with self.assertRaises(ValueError, msg=bad):
                parse_repo_ref(bad)

    def test_plan_skips_duplicates(self) -> None:
        files = [
            {"name": "model.safetensors", "size": 100},
            {"name": "pytorch_model.bin", "size": 100},
            {"name": "model.gguf", "size": 50},
            {"name": "onnx/model.onnx", "size": 10},
            {"name": "config.json", "size": 1},
        ]
        plan = plan_files(files, "hf")
        self.assertEqual({f["name"] for f in plan["files"]}, {"model.safetensors", "config.json"})
        self.assertEqual(plan["total_bytes"], 101)


class TestInspect(unittest.TestCase):
    def test_mlx_quantized(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "config.json").write_text(
                json.dumps(
                    {
                        "model_type": "llama",
                        "quantization": {"bits": 4, "group_size": 64},
                        "num_hidden_layers": 2,
                        "num_attention_heads": 4,
                        "num_key_value_heads": 2,
                        "hidden_size": 64,
                        "max_position_embeddings": 4096,
                    }
                )
            )
            _write_safetensors(p / "model.safetensors", "mlx")
            (p / "chat_template.jinja").write_text("<|channel|>final")
            info = inspect_dir(p)
            self.assertEqual(info["format"], "mlx")
            self.assertEqual(info["quant"]["bits"], 4)
            self.assertTrue(info["harmony"])
            self.assertEqual(info["context_length"], 4096)
            self.assertEqual(info["kv_bytes_per_token"], 2 * 2 * 2 * 16 * 2)

    def test_hf_and_gguf(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            hf = Path(d) / "hf"
            hf.mkdir()
            (hf / "config.json").write_text(json.dumps({"model_type": "qwen3"}))
            _write_safetensors(hf / "model.safetensors", "pt")
            self.assertEqual(inspect_dir(hf)["format"], "hf")

            gg = Path(d) / "gg"
            gg.mkdir()
            (gg / "m.Q4_K_M.gguf").write_bytes(b"GGUF")
            info = inspect_dir(gg)
            self.assertEqual(info["format"], "gguf")
            self.assertFalse(info["loadable"])
            self.assertFalse(info["convertible"])

    def test_mixed_quant(self) -> None:
        q = quant_info({"quantization": {"bits": 3, "group_size": 64, "model.layers.0.mlp": {"bits": 6}}})
        self.assertTrue(q["mixed"])

    def test_kv_missing_fields(self) -> None:
        self.assertIsNone(kv_bytes_per_token({"model_type": "x"}))

    def test_delete_only_inside_models_dir(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "models"
            inside = root / "m"
            inside.mkdir(parents=True)
            outside = Path(d) / "other"
            outside.mkdir()
            with self.assertRaises(PermissionError):
                delete_local(outside, root)
            with self.assertRaises(PermissionError):
                delete_local(root, root)
            with self.assertRaises(PermissionError):
                delete_local(root / ".." / "other", root)
            delete_local(inside, root)
            self.assertFalse(inside.exists())
            self.assertTrue(outside.exists())


class TestDefaults(unittest.TestCase):
    def test_slugify(self) -> None:
        self.assertEqual(slugify("mlx-community/Qwen3-4B-Instruct-4bit-mlx"), "qwen3-4b-instruct-4bit")

    def test_generation_config_wins(self) -> None:
        info = {
            "name": "org/m",
            "generation_config": {"temperature": 0.6, "top_p": 0.95, "top_k": 20},
            "thinking": True,
            "size_bytes": 2 * GB,
            "context_length": 40960,
            "kv_bytes_per_token": 131072,
        }
        s = suggest_preset(info, model_ref="/m", total_memory=16 * GB)
        p = s["preset"]
        self.assertEqual(p["model"], "/m")
        self.assertEqual(p["temperature"], 0.6)
        self.assertEqual(p["top_k"], 20)
        self.assertFalse(p["think"])
        self.assertLessEqual(p["max_context_tokens"], 32768)
        self.assertEqual(p["max_context_tokens"] % 1024, 0)

    def test_greedy_and_harmony(self) -> None:
        info = {"name": "x", "generation_config": {"do_sample": False}, "harmony": True, "thinking": True}
        p = suggest_preset(info, model_ref="x")["preset"]
        self.assertEqual(p["temperature"], 0.0)
        self.assertEqual(p["reasoning_effort"], "low")
        self.assertTrue(p["stop_after_final"])

    def test_memory_fit(self) -> None:
        self.assertEqual(memory_fit(4 * GB, 16 * GB)["level"], "ok")
        self.assertEqual(memory_fit(16 * GB, 16 * GB)["level"], "too_big")
        self.assertEqual(memory_fit(None, 16 * GB)["level"], "unknown")

    def test_conversion_bits(self) -> None:
        big = suggest_conversion({"name": "org/big", "params": 8_000_000_000}, 16 * GB)
        small = suggest_conversion({"name": "org/small", "params": 500_000_000}, 16 * GB)
        self.assertEqual(big["q_bits"], 4)
        self.assertEqual(small["q_bits"], 8)
        self.assertEqual(big["dest_name"], "big-4bit-mlx")

    def test_convert_cmd(self) -> None:
        cmd = convert_cmd(
            {"source": "/a", "dest": "/b", "q_bits": 4, "q_group_size": 64, "recipe": "mixed_3_6", "trust_remote_code": True}
        )
        self.assertIn("--quant-predicate", cmd)
        self.assertIn("mixed_3_6", cmd)
        self.assertIn("--trust-remote-code", cmd)
        self.assertEqual(cmd[cmd.index("--q-bits") + 1], "4")
        no_q = convert_cmd({"source": "/a", "dest": "/b", "quantize": False})
        self.assertNotIn("-q", no_q)


class TestConfigStore(unittest.TestCase):
    def test_validate(self) -> None:
        ok = validate({"presets": {"a": {"temperature": 0.2, "stop": ["\n"], "think": True}}})
        self.assertEqual(ok["errors"], [])
        bad = validate(
            {
                "presets": {
                    "a": {"temperature": "hot", "top_p": 2, "reasoning_effort": "max", "think": "yes", "bogus": 1}
                },
                "server": {"port": 70000},
            }
        )
        self.assertEqual(len(bad["errors"]), 5)
        self.assertTrue(any("bogus" in w for w in bad["warnings"]))

    def test_dump_roundtrip_keeps_header(self) -> None:
        src = (
            "# header comment\n\ndefault_profile: qwen25-3b-4bit\npresets:\n"
            "  s:\n    system: |\n      line one\n      line two\n    stop: [\"\\n\\n\"]\n"
        )
        data = parse_text(src)
        out = dump_yaml(data, leading_comments(src))
        self.assertTrue(out.startswith("# header comment"))
        self.assertEqual(parse_text(out), data)
        self.assertIn('stop: ["\\n\\n"]', out)

    def test_store_crud_with_backups(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ozek.yml"
            path.write_text("# mine\npresets:\n  a:\n    temperature: 0.1\n", encoding="utf-8")
            store = ConfigStore(load_config(path))
            cfg = store.upsert_preset("b", {"temperature": 0.5, "max_tokens": None})
            self.assertEqual(cfg.presets["b"], {"temperature": 0.5})
            store = ConfigStore(cfg)
            cfg = store.upsert_preset("a2", {"temperature": 0.2}, old_name="a")
            self.assertEqual(list(cfg.presets), ["a2", "b"])
            store = ConfigStore(cfg)
            cfg = store.delete_preset("b")
            self.assertEqual(list(cfg.presets), ["a2"])
            self.assertTrue(path.read_text().startswith("# mine"))
            self.assertGreaterEqual(len(ConfigStore(cfg).backups()), 3)
            with self.assertRaises(ValueError):
                ConfigStore(cfg).upsert_preset("x", {"temperature": "hot"})
            with self.assertRaises(ValueError):
                ConfigStore(cfg).save_text("presets: [unclosed")

    def test_example_config_writes_local_file(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            example = Path(d) / "ozek.example.yml"
            example.write_text("presets: {}\n", encoding="utf-8")
            store = ConfigStore(load_config(example))
            self.assertEqual(store.path, user_config_path())

    def test_first_save_does_not_copy_example_presets(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "ozek.yml"
            with mock.patch("ozek.admin.config_store.user_config_path", return_value=target):
                cfg = ConfigStore(load_config(bundled_example_path())).upsert_preset("mine", {"temperature": 0.3})
            self.assertEqual(cfg.path, target)
            self.assertEqual(list(cfg.presets), ["mine"])

    def test_bundled_templates_and_init(self) -> None:
        import contextlib
        import io

        from ozek.cli import main

        for t in ("ozek", "llmjp"):
            self.assertTrue(load_config(bundled_example_path(t)).presets, t)
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / "sub" / "ozek.yml"
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(["init", "--template", "llmjp", "--path", str(dest)]), 0)
                self.assertEqual(main(["init", "--path", str(dest)]), 1)
            self.assertIn("llmjp-short", load_config(dest).presets)

    def test_models_dir_relative_to_config(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ozek.yml"
            path.write_text("models_dir: ../Models\n", encoding="utf-8")
            self.assertEqual(models_dir_for(load_config(path)), (Path(d).parent / "Models").resolve())


if __name__ == "__main__":
    unittest.main()
