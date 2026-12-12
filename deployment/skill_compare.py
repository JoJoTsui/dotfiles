"""Report skill copies needing the shell's ownership and repair checks."""
import os
import stat
import sys


def compare(source, destinations):
    """Remove unequal destinations as we walk the validated source once."""
    mode = os.lstat(source).st_mode
    for root, path in list(destinations.items()):
        try:
            current = os.lstat(path)
            if current.st_mode != mode or (stat.S_ISREG(mode) and current.st_nlink != 1):
                del destinations[root]
        except OSError:
            del destinations[root]
    if not destinations:
        return
    if stat.S_ISDIR(mode):
        names = set(os.listdir(source))
        for root, path in list(destinations.items()):
            if names != set(os.listdir(path)):
                del destinations[root]
        for name in names:
            children = {root: os.path.join(path, name) for root, path in destinations.items()}
            compare(os.path.join(source, name), children)
            for root in destinations.keys() - children.keys():
                del destinations[root]
    elif stat.S_ISREG(mode):
        with open(source, "rb") as original:
            data = original.read()
        for root, path in list(destinations.items()):
            with open(path, "rb") as installed:
                if installed.read(len(data) + 1) != data:
                    del destinations[root]
    else:
        destinations.clear()


def main(library, home, inventory, *roots):
    with open(inventory, encoding="utf-8", newline="") as previous:
        managed = {line.rstrip("\n") for line in previous}
    count = 0
    for count, line in enumerate(sys.stdin, 1):
        name = line.rstrip("\n")
        matches = {root: os.path.join(home, root, name) for root in roots
                   if name + "|" + root in managed}
        try:
            compare(os.path.join(library, name), matches)
        except OSError:
            matches.clear()
        for root in roots:
            if root not in matches:
                print(name + "|" + root)
    print("complete", count)


if __name__ == "__main__":
    main(*sys.argv[1:])
