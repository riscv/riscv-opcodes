# riscv-opcodes

This repo enumerates standard RISC-V instruction opcodes and control and
status registers.  It also contains a script to convert them into several
formats (C, Scala, LaTeX).

Artifacts (encoding.h, latex-tables, etc) from this repo are used in other
tools and projects like Spike, PK, RISC-V Manual, etc.

## Project Structure

```bash
├── extensions             # instruction opcodes
├── extensions/unratified  # unratified instruction opcodes
├── encoding.h        # the template encoding.h file
├── Makefile          # makefile to generate artifacts
└── src/riscv_opcodes # python files to perform checks on
                      # the instructions and generate artifacts
```

## File Naming Policy

This project follows a very specific file structure to define the instruction encodings. All files
containing instruction encodings start with the prefix `rv`. These files can either be present in
the `extensions` directory (if the instructions have been ratified) or the `extensions/unratified` directory. The exact
file-naming policy and location is as mentioned below:

1. `rv_x` - contains instructions common within the 32-bit and 64-bit modes of extension X.
2. `rv32_x` - contains instructions present in rv32x only (absent in rv64x e.g.. brev8)
3. `rv64_x` - contains instructions present in rv64x only (absent in rv32x, e.g. addw)
4. `rv_x_y` - contains instructions when both extension X and Y are available/enabled. It is recommended to follow canonical ordering for such file names as specified by the spec.
5. `unratified` - this directory will also contain files similar to the above policies, but will
   correspond to instructions which have not yet been ratified.

When an instruction is present in multiple extensions and the spec is vague in defining the extension which owns the instruction, the instruction encoding must be placed in the first canonically ordered extension and should be imported(via the `$import` keyword) in the remaining extensions.

## Encoding Syntax


The encoding syntax uses `$` to indicate keywords. As of now 2 keywords have been identified : `$import` and `$pseudo_op` (described below). The syntax also uses `::` as a means to define the relationship between extension and instruction. `..` is used to define bit ranges. We use `#` to define comments in the files. All comments must be in a separate line. In-line comments are not supported.

Instruction syntaxes used in this project are broadly categorized into three:

- **regular instructions** :- these are instructions which hold a unique opcode in the encoding space. A very generic syntax guideline
  for these instructions is as follows:
  ```
  <instruction name> <arguments>
  ```
  where `<argument>` is either `<bit encoding>` or `<variable argument>`.

  Examples:
  ```
  lui     rd imm20 6..2=0x0D 1..0=3
  beq     bimm12hi rs1 rs2 bimm12lo 14..12=0 6..2=0x18 1..0=3
  ```
  The bit encodings are usually of 2 types:
    - *single bit assignment* : here the value of a single bit is assigned using syntax `<bit-position>=<value>`. For e.g. `6=1` means bit 6 should be 1. Here the value must be 1 or 0.
    - *range assignment*: here a range of bits is assigned a value using syntax: `<msb>..<lsb>=<val>`. For e.g. `31..24=0xab`. The value here can be either unsigned integer, hex (0x) or binary (0b).

- **pseudo_instructions** (a.k.a pseudo\_ops) - These are instructions which are aliases of regular instructions. Their encodings force
  certain restrictions over the regular instruction. The syntax for such instructions uses the `$pseudo_op` keyword as follows:
  ```
  $pseudo_op <extension>::<base-instruction> <instruction name> <instruction args> <bit-encodings>
  ```
  Here the `<extension>` specifies the extension which contains the base instruction. `<base-instruction>` indicates the name of the instruction
  this pseudo-instruction is an alias of. The remaining fields are the same as the regular instruction syntax, where all the args and the fields
  of the pseudo instruction are specified.

  Example:
  ```
  $pseudo_op rv_zicsr::csrrs frflags rd 19..15=0 31..20=0x001 14..12=2 6..2=0x1C 1..0=3
  ```

  If a ratified instruction is a pseudo\_op of a regular unratified
  instruction, it is recommended to maintain this pseudo\_op relationship i.e.
  define the new instruction as a pseudo\_op of the unratified regular
  instruction, as this avoids existence of overlapping opcodes for users who are
  experimenting with unratified extensions as well.

- **imported_instructions** - these are instructions which are borrowed from an extension into a new/different extension/sub-extension. Only regular instructions can be imported. Pseudo-op or already imported instructions cannot be imported. Example:
  ```
  $import rv32_zkne::aes32esmi
  ```

### RESTRICTIONS

Following are the restrictions one should keep in mind while defining $pseudo\_ops and $imported\_ops

- Pseudo-op or already imported instructions cannot be imported again in another file. One should
  always import base-instructions only.
- While defining a $pseudo\_op, the base-instruction itself cannot be a $pseudo\_op

## Flow for parse.py

The `parse.py` python file is used to perform checks on the current set of instruction encodings and also generates multiple artifacts : latex tables, encoding.h header file, etc. This section will provide a brief overview of the flow within the python file.

To start with, `parse.py` creates a list of all `rv*` files currently checked into the repo (including those inside the `unratified` directory as well).
It then starts parsing each file line by line. In the first pass, we only capture regular instructions and ignore the imported or pseudo instructions.
For each regular instruction, the following checks are performed :

  - for range-assignment syntax, the *msb* position must be higher than the *lsb* position
  - for range-assignment syntax, the value of the range must representable in the space identified by *msb* and *lsb*
  - values for the same bit positions should not be defined multiple times.
  - All bit positions must be accounted for (either as args or constant value fields)

Once the above checks are passed for a regular instruction, we then create a dictionary for this instruction which contains the following fields:
  - encoding : contains a 32-bit string defining the encoding of the instruction. Here `-` is used to represent instruction argument fields
  - extension : string indicating which extension/filename this instruction was picked from
  - mask : a 32-bit hex value indicating the bits of the encodings that must be checked for legality of that instruction
  - match : a 32-bit hex value indicating the values the encoding must take for the bits which are set as 1 in the mask above
  - variable_fields : This is list of args required by the instruction

The above dictionary elements are added to a main `instr_dict` dictionary under the instruction node. This process continues until all regular
instructions have been processed. In the second pass, we now process the `$pseudo_op` instructions. Here, we first check if the *base-instruction* of
this pseudo instruction exists in the relevant extension/filename or not. If it is present, the the remaining part of the syntax undergoes the same
checks as above. Once the checks pass and if the *base-instruction* is not already added to the main `instr_dict` then the pseudo-instruction is added to
the list. In the third, and final, pass we process the imported instructions.

The case where the *base-instruction* for a pseudo-instruction may not be present in the main `instr_dict` after the first pass is if the only a subset
of extensions are being processed such that the *base-instruction* is not included.


## Artifact Generation and Usage

The following artifacts can be generated using parse.py:

- instr\_dict.json : This is always generated by parse.py and contains the
  entire main dictionary `instr\_dict` in JSON format. Note, in this file the
  *dots* in an instruction are replaced with *underscores*. In previous
  versions of this project the generated file was instr\_dict.yaml. Note that
  JSON is a subset of YAML so the file can still be read by any YAML parser.
- encoding.out.h : this is the header file that is used by tools like spike, pk, etc
- instr-table.tex : the latex table of instructions used in the riscv-unpriv spec
- priv-instr-table.tex : the latex table of instruction used in the riscv-priv spec
- inst.chisel : chisel code to decode instructions
- inst.sverilog : system verilog code to decode instructions
- inst.rs : rust code containing mask and match variables for all instructions
- inst.spinalhdl : spinalhdl code to decode instructions
- inst.go : go code to decode instructions

To generate all the above artifacts for all instructions currently checked in, simply run `make` from the root-directory. [`uv`](https://docs.astral.sh/uv/) is required (see [easy installation instructions](https://docs.astral.sh/uv/getting-started/installation/)).

`make` should print the following log on the command-line:

```
Extensions selected : ['rv*', 'unratified/rv*']
INFO:: encoding.out.h generated successfully
INFO:: inst.chisel generated successfully
INFO:: inst.spinalhdl generated successfully
INFO:: inst.sverilog generated successfully
INFO:: inst.rs generated successfully
INFO:: inst.go generated successfully
INFO:: instr-table.tex generated successfully
INFO:: priv-instr-table.tex generated successfully
```

By default all extensions are enabled. To select only a subset of extensions you can change the `EXTENSIONS` variable of the makefile to contains only the file names of interest.
For example if you want only the I and M extensions you can do the following:

```bash
make EXTENSIONS='rv*_i rv*_m'
```

Which will print the following log:

```
Extensions selected : ['rv32_i', 'rv64_i', 'rv_i', 'rv64_m', 'rv_m']
INFO:: encoding.out.h generated successfully
INFO:: inst.chisel generated successfully
INFO:: inst.spinalhdl generated successfully
INFO:: inst.sverilog generated successfully
INFO:: inst.rs generated successfully
INFO:: inst.go generated successfully
INFO:: instr-table.tex generated successfully
INFO:: priv-instr-table.tex generated successfully
```

If you only want a specific artifact you can use one or more of the following targets : `c`, `rust`, `chisel`, `sverilog`, `latex`.
For example, if you want to generate the `c` based artifact with extensions as shown earlier, you can use the following command:

```bash
uv run riscv_opcodes -c 'rv*_i' 'rv*_m'
```
Which will print the following log:

```
Extensions selected : ['rv*_i', 'rv*_m']
INFO:: encoding.out.h generated successfully
```

or you can also use the `make` command as:

```bash
make encoding.out.h  EXTENSIONS='rv*_i rv*_m'
```
You can use the `clean` target to remove all artifacts.

### Using `mask` and `match` to encode and decode instructions

The `mask` and `match` fields describe the fixed bits of an instruction:

- `mask` has a `1` at each fixed bit position and a `0` at each variable bit position.
- `match` contains the expected values of the fixed bits, with variable bits set to `0`.

To encode an instruction, initialize the instruction word using **`match`**, not
`mask`, and insert the operand values into their corresponding bit positions.
To identify an instruction during decoding, compare the masked instruction word
with `match`: `(instruction & mask) == match`.

For example, generate the instruction dictionary for the base integer instructions
from the repository root:

```bash
uv run riscv_opcodes -c "rv_i"
```

The generated `instr_dict.json` contains an entry for `add` with `mask` equal to
`0xfe00707f` and `match` equal to `0x33`. The register field positions for this
instruction can be obtained from `arg_lut.csv`: `rd` occupies bits 11:7, `rs1`
occupies bits 19:15, and `rs2` occupies bits 24:20.

The following Python example encodes `add x5, x6, x7`, checks its fixed bits,
and extracts the register operands:

```python
import json

with open("instr_dict.json", encoding="utf-8") as f:
    instructions = json.load(f)

mask = int(instructions["add"]["mask"], 16)
match = int(instructions["add"]["match"], 16)

# Encode add x5, x6, x7.
rd, rs1, rs2 = 5, 6, 7
if not all(0 <= reg < 32 for reg in (rd, rs1, rs2)):
    raise ValueError("Register numbers must be between 0 and 31")
instruction = match | (rd << 7) | (rs1 << 15) | (rs2 << 20)
assert instruction == 0x007302b3

# Check the ADD encoding and extract its operands.
assert (instruction & mask) == match
rd = (instruction >> 7) & 0x1f
rs1 = (instruction >> 15) & 0x1f
rs2 = (instruction >> 20) & 0x1f
assert (rd, rs1, rs2) == (5, 6, 7)

# SUB x5, x6, x7 has a different funct7 field and does not match ADD.
assert (0x407302b3 & mask) != match
```

The operand shifts in this example apply specifically to the R-type `add`
instruction. Other instructions may have different operand layouts or split
immediate fields; use their corresponding field definitions and the ISA
specification when constructing their encodings. A mask/match comparison only
checks fixed encoding bits, so other instruction legality constraints and
potentially overlapping instruction aliases must be handled separately.

## Adding a new extension

To add a new extension of instructions, create an appropriate `rv*` file based on the policy defined in [File Structure](#file-naming-policy). Run `make` from the root directory to ensure that all checks pass and all artifacts are created correctly. A successful run should print the following log on the terminal:

```
Extensions selected : ['rv*', 'unratified/rv*']
INFO:: encoding.out.h generated successfully
INFO:: inst.chisel generated successfully
INFO:: inst.sverilog generated successfully
INFO:: inst.rs generated successfully
INFO:: instr-table.tex generated successfully
INFO:: priv-instr-table.tex generated successfully
```

Create a PR for review.

## Enabling Debug logs in parse.py

To enable debug logs in `parse.py` change `level=logging.INFO` to `level=logging.DEBUG` and run the python command. You will now see debug statements on
the terminal like below:
```
DEBUG:: Collecting standard instructions first
DEBUG:: Parsing File: ./rv_i
DEBUG::      Processing line: lui     rd imm20 6..2=0x0D 1..0=3
DEBUG::      Processing line: auipc   rd imm20 6..2=0x05 1..0=3
DEBUG::      Processing line: jal     rd jimm20                          6..2=0x1b 1..0=3
DEBUG::      Processing line: jalr    rd rs1 imm12              14..12=0 6..2=0x19 1..0=3
DEBUG::      Processing line: beq     bimm12hi rs1 rs2 bimm12lo 14..12=0 6..2=0x18 1..0=3
DEBUG::      Processing line: bne     bimm12hi rs1 rs2 bimm12lo 14..12=1 6..2=0x18 1..0=3
```

## How do I find where an instruction is defined?

From the repository root, you can use `grep "^\s*<instr-name>" extensions/rv* extensions/unratified/rv*` OR run `make` and open
`instr_dict.json` and search for the instruction you are looking for. Within
that instruction the `extension` field will indicate which file the
instruction was picked from.
