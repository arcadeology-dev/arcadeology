"""Entry point of arcadeology-cli.exe (portable build): the pysg engine. The app runs it as a child process for
every long job (sheets, validation, audio setup); advanced users can run pysg commands from a console with it."""
import sys

# A frozen executable ignores PYTHONIOENCODING / PYTHONUNBUFFERED: the app reads our output line by line in UTF-8.
for stream in (sys.stdout, sys.stderr):
    if stream is not None:
        stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

from pysg.__main__ import main  # noqa: E402

if __name__ == "__main__":
    main()
