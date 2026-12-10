import sys

chunk = b"x" * (1024 * 1024)
for _ in range(25):
    sys.stdout.buffer.write(chunk)
    sys.stderr.buffer.write(chunk)
