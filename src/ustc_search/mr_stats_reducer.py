#!/usr/bin/env python3
"""Hadoop Streaming Reducer: aggregate dimension counts and duplicate URL summary."""

import sys


def main() -> None:
    current_key = None
    current_sum = 0
    unique_urls = 0
    duplicate_urls = 0

    def emit(key: str, count: int) -> None:
        nonlocal unique_urls, duplicate_urls
        if key.startswith("url:"):
            unique_urls += 1
            if count > 1:
                duplicate_urls += count - 1
        else:
            print(f"{key}\t{count}")

    for line in sys.stdin:
        line = line.rstrip("\n")
        if not line:
            continue
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        key, val_str = parts
        try:
            val = int(val_str)
        except ValueError:
            continue

        if key == current_key:
            current_sum += val
        else:
            if current_key is not None:
                emit(current_key, current_sum)
            current_key = key
            current_sum = val

    if current_key is not None:
        emit(current_key, current_sum)

    print(f"dedup:unique_urls\t{unique_urls}")
    print(f"dedup:duplicate_urls\t{duplicate_urls}")


if __name__ == "__main__":
    main()
