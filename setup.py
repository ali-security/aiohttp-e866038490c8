import functools
import os
import pathlib
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Any, List, Optional

from setuptools import Extension, setup
from setuptools.command.build_ext import build_ext

if sys.version_info < (3, 6):
    raise RuntimeError("aiohttp 3.x requires Python 3.6+")


NO_EXTENSIONS: bool = bool(os.environ.get("AIOHTTP_NO_EXTENSIONS"))
HERE = pathlib.Path(__file__).parent
IS_GIT_REPO = (HERE / ".git").exists()
IS_CPYTHON = sys.implementation.name == "cpython"


if not IS_CPYTHON:
    NO_EXTENSIONS = True


if IS_GIT_REPO and not (HERE / "vendor/llhttp/README.md").exists():
    print("Install submodules when building from git clone", file=sys.stderr)
    print("Hint:", file=sys.stderr)
    print("  git submodule update --init", file=sys.stderr)
    sys.exit(2)


# NOTE: makefile cythonizes all Cython modules

_BROTLI_VENDOR = "aiohttp/_vendored/brotli_src"
_brotli_extension = Extension(
    "aiohttp._vendored._brotli",
    sources=[
        f"{_BROTLI_VENDOR}/python/_brotli.c",
        f"{_BROTLI_VENDOR}/c/common/constants.c",
        f"{_BROTLI_VENDOR}/c/common/context.c",
        f"{_BROTLI_VENDOR}/c/common/dictionary.c",
        f"{_BROTLI_VENDOR}/c/common/platform.c",
        f"{_BROTLI_VENDOR}/c/common/shared_dictionary.c",
        f"{_BROTLI_VENDOR}/c/common/transform.c",
        f"{_BROTLI_VENDOR}/c/dec/bit_reader.c",
        f"{_BROTLI_VENDOR}/c/dec/decode.c",
        f"{_BROTLI_VENDOR}/c/dec/huffman.c",
        f"{_BROTLI_VENDOR}/c/dec/prefix.c",
        f"{_BROTLI_VENDOR}/c/dec/state.c",
        f"{_BROTLI_VENDOR}/c/dec/static_init.c",
        f"{_BROTLI_VENDOR}/c/enc/backward_references.c",
        f"{_BROTLI_VENDOR}/c/enc/backward_references_hq.c",
        f"{_BROTLI_VENDOR}/c/enc/bit_cost.c",
        f"{_BROTLI_VENDOR}/c/enc/block_splitter.c",
        f"{_BROTLI_VENDOR}/c/enc/brotli_bit_stream.c",
        f"{_BROTLI_VENDOR}/c/enc/cluster.c",
        f"{_BROTLI_VENDOR}/c/enc/command.c",
        f"{_BROTLI_VENDOR}/c/enc/compound_dictionary.c",
        f"{_BROTLI_VENDOR}/c/enc/compress_fragment.c",
        f"{_BROTLI_VENDOR}/c/enc/compress_fragment_two_pass.c",
        f"{_BROTLI_VENDOR}/c/enc/dictionary_hash.c",
        f"{_BROTLI_VENDOR}/c/enc/encode.c",
        f"{_BROTLI_VENDOR}/c/enc/encoder_dict.c",
        f"{_BROTLI_VENDOR}/c/enc/entropy_encode.c",
        f"{_BROTLI_VENDOR}/c/enc/fast_log.c",
        f"{_BROTLI_VENDOR}/c/enc/histogram.c",
        f"{_BROTLI_VENDOR}/c/enc/literal_cost.c",
        f"{_BROTLI_VENDOR}/c/enc/memory.c",
        f"{_BROTLI_VENDOR}/c/enc/metablock.c",
        f"{_BROTLI_VENDOR}/c/enc/static_dict.c",
        f"{_BROTLI_VENDOR}/c/enc/static_dict_lut.c",
        f"{_BROTLI_VENDOR}/c/enc/static_init.c",
        f"{_BROTLI_VENDOR}/c/enc/utf8_util.c",
    ],
    include_dirs=[f"{_BROTLI_VENDOR}/c/include"],
    # Non-CPython interpreters install from the sdist; keep a C compiler
    # optional there ("br" then fails closed unless Brotli >= 1.2 is present).
    optional=not IS_CPYTHON,
)

extensions = [
    Extension("aiohttp._websocket", ["aiohttp/_websocket.c"]),
    Extension(
        "aiohttp._http_parser",
        [
            "aiohttp/_http_parser.c",
            "aiohttp/_find_header.c",
            "vendor/llhttp/build/c/llhttp.c",
            "vendor/llhttp/src/native/api.c",
            "vendor/llhttp/src/native/http.c",
        ],
        define_macros=[("LLHTTP_STRICT_MODE", 0)],
        include_dirs=["vendor/llhttp/build"],
    ),
    Extension("aiohttp._helpers", ["aiohttp/_helpers.c"]),
    Extension("aiohttp._http_writer", ["aiohttp/_http_writer.c"]),
    _brotli_extension,
]


def _parallel_compile(
    compiler: Any,
    sources: List[str],
    output_dir: Optional[str] = None,
    macros: Any = None,
    include_dirs: Any = None,
    debug: int = 0,
    extra_preargs: Any = None,
    extra_postargs: Any = None,
    depends: Any = None,
) -> List[str]:
    """``CCompiler.compile`` with the per-source compile steps run concurrently."""
    macros, objects, extra_postargs, pp_opts, build = compiler._setup_compile(
        output_dir, macros, include_dirs, sources, depends, extra_postargs
    )
    cc_args = compiler._get_cc_args(pp_opts, debug, extra_preargs)

    def _compile_one(obj: str) -> None:
        if obj in build:
            src, ext = build[obj]
            compiler._compile(obj, src, ext, cc_args, extra_postargs, pp_opts)

    with ThreadPoolExecutor(max_workers=os.cpu_count() or 1) as pool:
        list(pool.map(_compile_one, objects))
    return objects


class _BuildExt(build_ext):
    """Compile the sources of each extension in parallel.

    The vendored Brotli extension has ~36 C sources, which distutils compiles
    one at a time; that overruns the emulated (QEMU) wheel build jobs.
    """

    def build_extensions(self) -> None:
        # MSVC overrides ``compile``; only the generic Unix compiler is wrapped.
        if self.compiler.compiler_type == "unix":
            self.compiler.compile = functools.partial(_parallel_compile, self.compiler)
        super().build_extensions()


build_type = "Pure" if NO_EXTENSIONS else "Accelerated"
if NO_EXTENSIONS:
    setup_kwargs = {"ext_modules": [_brotli_extension]}
else:
    setup_kwargs = {"ext_modules": extensions}
setup_kwargs["cmdclass"] = {"build_ext": _BuildExt}

print("*********************", file=sys.stderr)
print("* {build_type} build *".format_map(locals()), file=sys.stderr)
print("*********************", file=sys.stderr)
setup(**setup_kwargs)
