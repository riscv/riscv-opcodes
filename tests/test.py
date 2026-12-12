#!/usr/bin/env python3

import copy
import logging
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from riscv_opcodes.c_utils import git_short_hash, make_c
from riscv_opcodes.shared_utils import (
    InstrDict,
    add_segmented_vls_insn,
    check_arg_lut,
    check_overlapping_bits,
    create_inst_dict,
    extract_isa_type,
    handle_arg_lut_mapping,
    initialize_encoding,
    is_rv_variant,
    overlaps,
    pad_to_equal_length,
    parse_instruction_line,
    process_enc_line,
    process_fixed_ranges,
    process_standard_instructions,
    read_extension_file,
    same_base_isa,
    update_encoding_for_fixed_range,
    validate_bit_range,
)


class EncodingUtilsTest(unittest.TestCase):
    """Tests for basic encoding utilities"""

    def setUp(self):
        self.logger = logging.getLogger()
        self.logger.disabled = True

    def test_initialize_encoding(self):
        """Test encoding initialization with different bit lengths"""
        self.assertEqual(initialize_encoding(32), ["-"] * 32)
        self.assertEqual(initialize_encoding(16), ["-"] * 16)
        self.assertEqual(initialize_encoding(), ["-"] * 32)  # default case

    def test_validate_bit_range(self):
        """Test bit range validation"""
        # Valid cases
        validate_bit_range(7, 3, 15, "test_instr")  # 15 fits in 5 bits
        validate_bit_range(31, 0, 0xFFFFFFFF, "test_instr")  # max 32-bit value

        # Invalid cases
        with self.assertRaises(SystemExit):
            validate_bit_range(3, 7, 1, "test_instr")  # msb < lsb
        with self.assertRaises(SystemExit):
            validate_bit_range(3, 0, 16, "test_instr")  # value too large for range

    def test_parse_instruction_line(self):
        """Test instruction line parsing"""
        name, remaining = parse_instruction_line("add.w r1, r2, r3")
        self.assertEqual(name, "add_w")
        self.assertEqual(remaining, "r1, r2, r3")

        name, remaining = parse_instruction_line("lui rd imm20 6..2=0x0D")
        self.assertEqual(name, "lui")
        self.assertEqual(remaining, "rd imm20 6..2=0x0D")


class BitManipulationTest(unittest.TestCase):
    """Tests for bit manipulation and checking functions"""

    def setUp(self):
        self.logger = logging.getLogger()
        self.logger.disabled = True
        self.test_encoding = initialize_encoding()

    def test_check_overlapping_bits(self):
        """Test overlapping bits detection"""
        # Valid case - no overlap
        self.test_encoding[31 - 5] = "-"
        check_overlapping_bits(self.test_encoding, 5, "test_instr")

        # Invalid case - overlap
        self.test_encoding[31 - 5] = "1"
        with self.assertRaises(SystemExit):
            check_overlapping_bits(self.test_encoding, 5, "test_instr")

    def test_update_encoding_for_fixed_range(self):
        """Test encoding updates for fixed ranges"""
        encoding = initialize_encoding()
        update_encoding_for_fixed_range(encoding, 6, 2, 0x0D, "test_instr")

        # Check specific bits are set correctly
        self.assertEqual(encoding[31 - 6 : 31 - 1], ["0", "1", "1", "0", "1"])

    def test_process_fixed_ranges(self):
        """Test processing of fixed bit ranges"""
        encoding = initialize_encoding()
        remaining = "rd imm20 6..2=0x0D 1..0=3"

        result = process_fixed_ranges(remaining, encoding, "test_instr")
        self.assertNotIn("6..2=0x0D", result)
        self.assertNotIn("1..0=3", result)


class EncodingArgsTest(unittest.TestCase):
    """Tests for encoding arguments handling"""

    def setUp(self):
        self.logger = logging.getLogger()
        self.logger.disabled = True

    @patch.dict("riscv_opcodes.shared_utils.arg_lut", {"rd": (11, 7), "rs1": (19, 15)})
    def test_check_arg_lut(self):
        """Test argument lookup table checking"""
        encoding_args = initialize_encoding()
        args = ["rd", "rs1"]
        check_arg_lut(args, encoding_args, "test_instr")

        # Verify encoding_args has been updated correctly
        self.assertEqual(encoding_args[31 - 11 : 31 - 6], ["rd"] * 5)
        self.assertEqual(encoding_args[31 - 19 : 31 - 14], ["rs1"] * 5)

    @patch.dict("riscv_opcodes.shared_utils.arg_lut", {"rs1": (19, 15)})
    def test_handle_arg_lut_mapping(self):
        """Test handling of argument mappings"""
        # Valid mapping
        result = handle_arg_lut_mapping("rs1=new_arg", "test_instr")
        self.assertEqual(result, "rs1=new_arg")

        # Invalid mapping
        with self.assertRaises(SystemExit):
            handle_arg_lut_mapping("invalid_arg=new_arg", "test_instr")


class ISAHandlingTest(unittest.TestCase):
    """Tests for ISA type handling and validation"""

    def test_extract_isa_type(self):
        """Test ISA type extraction"""
        self.assertEqual(extract_isa_type("rv32_i"), "rv32")
        self.assertEqual(extract_isa_type("rv64_m"), "rv64")
        self.assertEqual(extract_isa_type("rv_c"), "rv")

    def test_is_rv_variant(self):
        """Test RV variant checking"""
        self.assertTrue(is_rv_variant("rv32", "rv"))
        self.assertTrue(is_rv_variant("rv", "rv64"))
        self.assertFalse(is_rv_variant("rv32", "rv64"))

    def test_same_base_isa(self):
        """Test base ISA comparison"""
        self.assertTrue(same_base_isa("rv32_i", ["rv32_m", "rv32_a"]))
        self.assertTrue(same_base_isa("rv_i", ["rv32_i", "rv64_i"]))
        self.assertFalse(same_base_isa("rv32_i", ["rv64_m"]))


class StringManipulationTest(unittest.TestCase):
    """Tests for string manipulation utilities"""

    def test_pad_to_equal_length(self):
        """Test string padding"""
        str1, str2 = pad_to_equal_length("101", "1101")
        self.assertEqual(len(str1), len(str2))
        self.assertEqual(str1, "-101")
        self.assertEqual(str2, "1101")

    def test_overlaps(self):
        """Test string overlap checking"""
        self.assertTrue(overlaps("1-1", "101"))
        self.assertTrue(overlaps("---", "101"))
        self.assertFalse(overlaps("111", "101"))


class InstructionProcessingTest(unittest.TestCase):
    """Tests for instruction processing and validation"""

    def setUp(self):
        self.logger = logging.getLogger()
        self.logger.disabled = True
        # Create a patch for arg_lut
        self.arg_lut_patcher = patch.dict(
            "riscv_opcodes.shared_utils.arg_lut", {"rd": (11, 7), "imm20": (31, 12)}
        )
        self.arg_lut_patcher.start()

    def tearDown(self):
        self.arg_lut_patcher.stop()

    @patch("riscv_opcodes.shared_utils.fixed_ranges")
    @patch("riscv_opcodes.shared_utils.single_fixed")
    def test_process_enc_line(self, mock_single_fixed: Mock, mock_fixed_ranges: Mock):
        """Test processing of encoding lines"""
        # Setup mock return values
        mock_fixed_ranges.findall.return_value = [(6, 2, "0x0D")]
        mock_fixed_ranges.sub.return_value = "rd imm20"
        mock_single_fixed.findall.return_value = []
        mock_single_fixed.sub.return_value = "rd imm20"

        # Create a mock for split() that returns the expected list
        mock_split = Mock(return_value=["rd", "imm20"])
        mock_single_fixed.sub.return_value = Mock(split=mock_split)

        name, data = process_enc_line("lui rd imm20 6..2=0x0D", "rv_i")

        self.assertEqual(name, "lui")
        self.assertEqual(data["extension"], ["rv_i"])
        self.assertIn("rd", data["variable_fields"])
        self.assertIn("imm20", data["variable_fields"])

    def test_process_standard_instructions(self):
        """Test processing of standard instructions"""
        lines = [
            "add rd rs1 rs2 31..25=0 14..12=0 6..2=0x0C 1..0=3",
            "sub rd rs1 rs2 31..25=0x20 14..12=0 6..2=0x0C 1..0=3",
            "$pseudo add_pseudo rd rs1 rs2",  # Should be skipped
            "$import rv32i::mul",  # Should be skipped
        ]

        instr_dict: InstrDict = {}
        file_name = "rv32i"

        with patch("riscv_opcodes.shared_utils.process_enc_line") as mock_process_enc:
            # Setup mock return values
            mock_process_enc.side_effect = [
                ("add", {"extension": ["rv32i"], "encoding": "encoding1"}),
                ("sub", {"extension": ["rv32i"], "encoding": "encoding2"}),
            ]

            process_standard_instructions(lines, instr_dict, file_name)

            # Verify process_enc_line was called twice (skipping pseudo and import)
            self.assertEqual(mock_process_enc.call_count, 2)

            # Verify the instruction dictionary was updated correctly
            self.assertEqual(len(instr_dict), 2)
            self.assertIn("add", instr_dict)
            self.assertIn("sub", instr_dict)

    def test_zfbfmin_instructions(self):
        """Test Zfbfmin encodings without selecting Zfhmin"""
        expected = {
            "fcvt_bf16_s": (0x44800053, 0xFFF0007F),
            "fcvt_s_bf16": (0x40600053, 0xFFF0007F),
            "flh": (0x1007, 0x707F),
            "fsh": (0x1027, 0x707F),
            "fmv_x_h": (0xE4000053, 0xFFF0707F),
            "fmv_h_x": (0xF4000053, 0xFFF0707F),
        }
        for xlen in (32, 64):
            extensions = ["rv_i", f"rv{xlen}_i", "rv_zicsr", "rv_f", "rv_zfbfmin"]
            if xlen == 64:
                extensions.append("rv64_f")
            instr_dict = create_inst_dict(extensions)
            for name, (match, mask) in expected.items():
                with self.subTest(xlen=xlen, instruction=name):
                    self.assertIn(name, instr_dict)
                    self.assertEqual(int(instr_dict[name]["match"], 16), match)
                    self.assertEqual(int(instr_dict[name]["mask"], 16), mask)
                    self.assertIn("rv_zfbfmin", instr_dict[name]["extension"])

    def test_read_extension_file(self):
        """
        Check that read_extension_file works.
        """
        # Ratified
        read_extension_file("rv_a")
        # Unratified
        read_extension_file("rv_zbp")
        # Nonexistent
        with self.assertRaises(SystemExit):
            read_extension_file("floop")

    def test_rv32_zilsd_load_store_pair(self):
        """Test that RV32 Zilsd includes both register-pair instructions"""
        for include_pseudo in (False, True):
            instr_dict = create_inst_dict(
                ["rv_i", "rv32_i", "rv32_zilsd"], include_pseudo=include_pseudo
            )
            for name, match, mask, fields in (
                ("ld", 0x3003, 0x70FF, ["rd_e", "rs1", "imm12"]),
                ("sd", 0x3023, 0x10707F, ["imm12hi", "rs1", "rs2_e", "imm12lo"]),
            ):
                with self.subTest(include_pseudo=include_pseudo, instruction=name):
                    self.assertIn(name, instr_dict)
                    instruction = instr_dict[name]
                    self.assertEqual(int(instruction["match"], 16), match)
                    self.assertEqual(int(instruction["mask"], 16), mask)
                    self.assertEqual(instruction["variable_fields"], fields)
                    self.assertEqual(instruction["extension"], ["rv32_zilsd"])

    def test_add_segmented_vls_insn_preserves_input(self):
        """Test that segment expansion preserves generic vector encodings"""
        instr_dict = create_inst_dict(["rv_v"])
        original_dict = copy.deepcopy(instr_dict)
        expanded_dict = add_segmented_vls_insn(instr_dict)

        for name in original_dict:
            self.assertEqual(instr_dict[name], original_dict[name], name)

        for name, base_word in (("vle32_v", 0x02056407), ("vse32_v", 0x02056427)):
            for nf in range(8):
                with self.subTest(instruction=name, nf=nf):
                    word = base_word | (nf << 29)
                    generic = instr_dict[name]
                    self.assertEqual(
                        word & int(generic["mask"], 16), int(generic["match"], 16)
                    )
                    segment_name = name if nf == 0 else f"{name[:2]}seg{nf + 1}e32_v"
                    segment = expanded_dict[segment_name]
                    self.assertNotIn("nf", segment["variable_fields"])
                    self.assertEqual(
                        word & int(segment["mask"], 16), int(segment["match"], 16)
                    )

    def test_zalasr_instruction_widths(self):
        """Test that doubleword Zalasr instructions are RV64-only"""
        common = {"lb_aq", "lh_aq", "lw_aq", "sb_rl", "sh_rl", "sw_rl"}
        doubleword = {
            "ld_aq": ("0x3400302f", "0xfdf0707f"),
            "sd_rl": ("0x3a00302f", "0xfa007fff"),
        }
        rv32 = create_inst_dict(["rv_zalasr"])
        self.assertEqual(set(rv32), common)

        rv64 = create_inst_dict(["rv_zalasr", "rv64_zalasr"])
        self.assertEqual(set(rv64), common | doubleword.keys())
        for name, (match, mask) in doubleword.items():
            with self.subTest(instruction=name):
                self.assertEqual(rv64[name]["extension"], ["rv64_zalasr"])
                self.assertEqual(rv64[name]["match"], match)
                self.assertEqual(rv64[name]["mask"], mask)

    def test_zicfiss_ssamoswap_widths(self):
        """Test that ssamoswap.d is RV64-only"""
        rv32 = create_inst_dict(["rv_zicfiss"])
        self.assertIn("ssamoswap_w", rv32)
        self.assertNotIn("ssamoswap_d", rv32)

        rv64 = create_inst_dict(["rv_zicfiss", "rv64_zicfiss"])
        self.assertEqual(set(rv64), rv32.keys() | {"ssamoswap_d"})
        self.assertEqual(rv64["ssamoswap_d"]["extension"], ["rv64_zicfiss"])
        self.assertEqual(rv64["ssamoswap_d"]["match"], "0x4800302f")
        self.assertEqual(rv64["ssamoswap_d"]["mask"], "0xf800707f")


class FloatingPointOperandNamingTest(unittest.TestCase):
    """Floating-point operands use fd/fs# names - see issue #190"""

    def setUp(self):
        self.logger = logging.getLogger()
        self.logger.disabled = True

    def _extension_file(self, name: str) -> str:
        return (pathlib.Path(__file__).parent.parent / "extensions" / name).read_text(
            encoding="utf-8"
        )

    def test_rv_f_uses_fp_operand_names(self):
        """Arithmetic FP instructions name their operands fd/fs1/fs2/fs3"""
        for line in self._extension_file("rv_f").splitlines():
            if line.split() and line.split()[0] == "fadd.s":
                operands = line.split()[1:]
                self.assertEqual(operands[:3], ["fd", "fs1", "fs2"])
                break
        else:
            self.fail("fadd.s not found in extensions/rv_f")

    def test_arg_lut_has_fp_operand_rows(self):
        """arg_lut.csv pairs each fd/fs# name with its parent positions"""
        rows = {}
        arg_lut = (pathlib.Path(__file__).parent.parent / "arg_lut.csv").read_text(
            encoding="utf-8"
        )
        for row in arg_lut.splitlines():
            parts = [p.strip().strip('"') for p in row.split(",")]
            if len(parts) == 3:
                rows[parts[0]] = (int(parts[1]), int(parts[2]))
        self.assertEqual(rows["fd"], rows["rd"])
        self.assertEqual(rows["fs1"], rows["rs1"])
        self.assertEqual(rows["fs2"], rows["rs2"])
        self.assertEqual(rows["fs3"], rows["rs3"])

    def test_latex_mapping_renders_fp_operands_unchanged(self):
        """LaTeX output stays byte-identical: fd/fs# render the same as rd/rs#"""
        from riscv_opcodes.constants import latex_mapping

        self.assertEqual(latex_mapping["fd"], latex_mapping["rd"])
        self.assertEqual(latex_mapping["fs1"], latex_mapping["rs1"])
        self.assertEqual(latex_mapping["fs2"], latex_mapping["rs2"])
        self.assertEqual(
            latex_mapping["fs3"],
            "rs3",
        )  # rs3 is not in the mapping: it renders raw
        self.assertEqual(latex_mapping["fd_p"], latex_mapping["rd_p"])
        self.assertEqual(latex_mapping["fs2_p"], latex_mapping["rs2_p"])
        self.assertEqual(latex_mapping["c_fs2"], latex_mapping["c_rs2"])


class GitShortHashTest(unittest.TestCase):
    """make_c() must not depend on git being available."""

    def test_returns_short_hash(self):
        done = Mock(returncode=0, stdout="abc1234\n", stderr="")
        with patch("riscv_opcodes.c_utils.subprocess.run", return_value=done) as run:
            self.assertEqual(git_short_hash(), "abc1234")
        self.assertEqual(run.call_args[0][0], ["git", "log", "-1", "--format=%h"])
        self.assertTrue(run.call_args[1]["capture_output"])

    def test_git_missing(self):
        with patch("riscv_opcodes.c_utils.subprocess.run", side_effect=FileNotFoundError):
            self.assertEqual(git_short_hash(), "")

    def test_git_missing_with_default(self):
        with patch("riscv_opcodes.c_utils.subprocess.run", side_effect=OSError):
            self.assertEqual(git_short_hash("unknown"), "unknown")

    def test_not_a_repository(self):
        done = Mock(returncode=128, stdout="", stderr="fatal: not a git repository")
        with patch("riscv_opcodes.c_utils.subprocess.run", return_value=done):
            self.assertEqual(git_short_hash(), "")

    def test_timeout(self):
        expired = subprocess.TimeoutExpired(cmd="git", timeout=5)
        with patch("riscv_opcodes.c_utils.subprocess.run", side_effect=expired):
            self.assertEqual(git_short_hash("unknown"), "unknown")

    def _render_header(self, hash_value):
        instr_dict = {"add": {"match": "0x33", "mask": "0xfe00707f"}}
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                with patch(
                    "riscv_opcodes.c_utils.git_short_hash", return_value=hash_value
                ):
                    make_c(instr_dict)
                text = pathlib.Path("encoding.out.h").read_text(encoding="utf-8")
            finally:
                os.chdir(cwd)
        lines = [line for line in text.splitlines() if "riscv/riscv-opcodes" in line]
        self.assertEqual(len(lines), 1)
        return lines[0]

    def test_header_with_hash(self):
        line = self._render_header("abc1234")
        self.assertTrue(line.endswith("(abc1234)"), line)

    def test_header_without_hash(self):
        line = self._render_header("")
        self.assertFalse(line.endswith("()"), line)
        self.assertTrue(line.rstrip().endswith("riscv-opcodes"), line)


if __name__ == "__main__":
    unittest.main()
