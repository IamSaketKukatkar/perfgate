"""A small, repeatable workload for demos and experiments.

It counts primes with a sieve, several times over. ``--slowdown 10`` does 10%
more rounds, which is a known, deliberate regression for PerfGate to find.
``--extra-mb 50`` also keeps 50 MB of memory allocated while it runs.
"""

import argparse


def count_primes(limit: int) -> int:
    sieve = bytearray([1]) * (limit + 1)
    sieve[0:2] = b"\x00\x00"
    for i in range(2, int(limit**0.5) + 1):
        if sieve[i]:
            sieve[i * i :: i] = bytearray(len(range(i * i, limit + 1, i)))
    return sum(sieve)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=300)
    parser.add_argument("--slowdown", type=float, default=0.0, help="percent extra work")
    parser.add_argument("--extra-mb", type=int, default=0, help="extra memory to hold")
    args = parser.parse_args()

    ballast = bytearray(args.extra_mb * 1024 * 1024)  # touched below, so it is real memory
    for i in range(0, len(ballast), 4096):
        ballast[i] = 1

    rounds = round(args.rounds * (1 + args.slowdown / 100))
    total = 0
    for _ in range(rounds):
        total += count_primes(200_000)
    print(total, len(ballast))


if __name__ == "__main__":
    main()
