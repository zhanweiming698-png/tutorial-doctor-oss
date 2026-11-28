"""Emit results produced by the restricted interpreter."""

import json
import sys
from typing import TypedDict

from restricted import Interpreter, UnsupportedSyntax, parse

OUTPUT_LIMIT = 65536


class Request(TypedDict):
    nonce: str
    blocks: list[tuple[int, str]]


class Capture:
    def __init__(self) -> None:
        self.data = bytearray()
        self.truncated = False

    def write(self, value: str) -> None:
        remaining = OUTPUT_LIMIT - len(self.data)
        encoded = value[:remaining].encode("utf-8", errors="replace")
        self.data.extend(encoded[:remaining])
        self.truncated |= len(value) > remaining or len(encoded) > remaining

    def text(self) -> str:
        return self.data.decode("utf-8", errors="ignore")


def main() -> int:
    request: Request = json.load(sys.stdin)
    interpreter = Interpreter()
    for index, source in request["blocks"]:
        channels = {"stdout": Capture(), "stderr": Capture()}
        exc_type = exc_msg = lineno = None
        status = "passed"
        module_path = None

        def output(channel: str, value: str, channels: dict[str, Capture] = channels) -> None:
            channels[channel].write(value)

        interpreter.lineno = None
        try:
            interpreter.execute(parse(source).body, output)
        except ModuleNotFoundError:
            return 11
        except (UnsupportedSyntax, RecursionError, UnicodeError) as error:
            status = "unsupported_syntax"
            exc_type = "UnsupportedSyntax"
            exc_msg = "syntax outside the restricted language"
            if isinstance(error, UnsupportedSyntax):
                module_path = error.module_path
                lineno = error.lineno
            if module_path is None and lineno is None:
                lineno = interpreter.lineno
        except (ArithmeticError, AssertionError, ImportError, NameError,
                SyntaxError, TypeError, ValueError) as error:
            status = "tutorial_error"
            exc_type = type(error).__name__
            exc_msg = str(error)[:4096].encode(errors="replace")[:4096].decode(errors="ignore")
            lineno = error.lineno if isinstance(error, SyntaxError) else interpreter.lineno
        print(json.dumps({
            "schema_version": 3,
            "run_nonce": request["nonce"],
            "block_index": index,
            "status": status,
            "exc_type": exc_type,
            "exc_msg": exc_msg,
            "lineno": lineno,
            "module_path": module_path,
            "stdout": channels["stdout"].text(),
            "stderr": channels["stderr"].text(),
            "stdout_truncated": channels["stdout"].truncated,
            "stderr_truncated": channels["stderr"].truncated,
        }), flush=True)
        if status == "unsupported_syntax":
            return 12
        if status == "tutorial_error":
            return 10
    return 0


if __name__ == "__main__":
    sys.exit(main())
