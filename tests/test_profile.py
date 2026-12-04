import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from cp2pdf.core.code_processor import compute_kactl_hash
from cp2pdf.core.profile import (
    BUILTIN_PRESETS,
    BuildProfile,
    ItemOverride,
    PROFILE_SCHEMA,
    get_preset_profile,
    latex_escape,
)


class TestProfileAndPresets(unittest.TestCase):
    def test_schema_fields_exist_on_profile(self):
        profile = BuildProfile()
        for cat in PROFILE_SCHEMA:
            for fd in cat["fields"]:
                val = profile.get_value(fd["section"], fd["key"])
                self.assertIsNotNone(val)

    def test_presets_and_roundtrip_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            for key in BUILTIN_PRESETS:
                prof = get_preset_profile(key)
                prof.item_overrides["Math/math.cpp"] = ItemOverride(
                    title="Modular Math",
                    complexity="O(log N)",
                    page_break_before=True,
                )
                prof.selected_rel_paths = ["Math/math.cpp"]
                out_json = os.path.join(tmp, f"{key}.json")
                prof.save_json(out_json)
                loaded = BuildProfile.load_json(out_json)
                self.assertEqual(loaded.to_dict(), prof.to_dict())

    def test_latex_escape(self):
        raw = r"a_b & c% #d $e {f} \g ~ ^"
        esc = latex_escape(raw)
        self.assertIn(r"\_", esc)
        self.assertIn(r"\&", esc)
        self.assertIn(r"\%", esc)
        self.assertIn(r"\#", esc)
        self.assertIn(r"\$", esc)
        self.assertIn(r"\{f\}", esc)
        self.assertIn(r"\textbackslash{}", esc)
        self.assertIn(r"\textasciitilde{}", esc)
        self.assertIn(r"\textasciicircum{}", esc)

    def test_kactl_hash_ignores_whitespace_and_comments(self):
        a = "int add(int a, int b) { // sum\n  return a + b;\n}\n"
        b = "int add(int a,int b){/*multi*/return a+b;}"
        self.assertEqual(compute_kactl_hash(a, ".cpp"), compute_kactl_hash(b, ".cpp"))
        self.assertEqual(len(compute_kactl_hash(a, ".cpp")), 6)


if __name__ == "__main__":
    unittest.main()
