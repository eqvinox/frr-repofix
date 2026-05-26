import sys
import os
import pprint
import subprocess
import time
import argparse
from pathlib import Path

selfdir = Path(os.path.dirname(os.path.abspath(__file__)))

argp = argparse.ArgumentParser(description="FRR repo fixer")
argp.add_argument(
    "--ignore-wd", action="store_true", help="ignore checked-out branches"
)
argp.add_argument(
    "--force-wd", action="store_true", help="rewrite checked-out branches (DANGEROUS)"
)

args = argp.parse_args()

if not os.path.exists(".git") and not os.path.exists("packed-refs"):
    sys.stderr.write("must execute this in a git root\n")
    sys.exit(1)
if os.path.isfile(".git"):
    sys.stderr.write("cannot execute this tool in a workdir\n")
    sys.exit(1)


def cc(what=""):
    if os.isatty(2) and "NO_COLOR" not in os.environ:
        return f"\033[{what}m"
    return ""


refs_ln = subprocess.check_output(
    [
        "git",
        "for-each-ref",
        "--contains",
        "747af764419291c802480665d7a7e918eae8c112",
        "--contains",
        "a9c02bfed14f100cb16d438f4641057228edd568",
        "--python",
        "--format=(%(objectname), %(objecttype), %(refname), %(worktreepath))",
    ],
    encoding="UTF-8",
)

aff = []
aff_wd = []
remotes = {}

for line in refs_ln.splitlines():
    oid, kind, name, wd = eval(line)

    if name.startswith("refs/remotes/"):
        rname = name.removeprefix("refs/remotes/")
        remote, _ = rname.split("/", maxsplit=1)
        remotes.setdefault(remote, []).append(rname)
        continue

    if os.path.exists(wd + "/packed-refs"):
        wd = ""
    if wd != "":
        aff_wd.append(name)
        sys.stderr.write(
            f"{cc('91')}** affected {name} is checked out at {wd!r}{cc()}\n"
        )
    else:
        aff.append(name)
        sys.stderr.write(f"{cc('31')}affected: {name}{cc()}\n")

if remotes:
    for remote, n in remotes.items():
        try:
            url = subprocess.check_output(
                ["git", "remote", "get-url", remote], encoding="UTF-8"
            ).strip()
        except subprocess.CalledProcessError:
            url = "???"
        sys.stderr.write(
            f"{cc('33')}remote [{remote}] {url} has {len(n)} affected branches{cc()}\n"
        )

targets = []
targets.extend(aff)

if aff_wd:
    if args.ignore_wd:
        sys.stderr.write(
            f"{cc('94;1')}ignoring {len(aff_wd)} checked-out git trees{cc()}\n"
        )
    elif args.force_wd:
        sys.stderr.write(
            f"{cc('95;1')}forcing rewrite on {len(aff_wd)} checked-out git trees{cc()}\n"
        )
        sys.stderr.write(
            f"{cc('105;30;1')} THIS MAY DESTROY DATA/PENDING WORK.  YOU HAVE BEEN WARNED. {cc()}\n"
        )
        sys.stderr.write(
            f"{cc('95;1')}sleeping for 10 seconds to allow hitting Ctrl+C to abort{cc()}\n"
        )
        time.sleep(10)
        targets.extend(aff_wd)
    else:
        sys.stderr.write(
            f"{cc('95;1')}refusing to operate with checked-out git trees{cc()}\n"
        )
        sys.exit(1)

with open(selfdir / "new-commits", "rb") as newfd:
    subprocess.check_call(["git", "fast-import"], stdin=newfd)

data = subprocess.check_output(
    [
        "git",
        "fast-export",
        #
        "--signed-tags=warn-strip",
        "--signed-commits=warn-strip",
        "--tag-of-filtered-object=drop",
        #
        "-M",
        "-C",
        "--no-data",
        "--reference-excluded-parents",
        "--show-original-ids",
        "--export-marks=" + str(selfdir / "export-marks"),
    ]
    + targets
    + [
        # "refs/heads/master",
        # "refs/tags/base_10.6",
        # "refs/tags/docker/10.6.0",
        # "refs/tags/docker/10.6.1",
        # "refs/tags/frr-10.6.0",
        # "refs/tags/frr-10.6.0-dev",
        # "refs/tags/frr-10.6.0-rc1",
        # "refs/tags/frr-10.6.1",
        # "refs/tags/frr-10.7.0-dev",
        "^a9c02bfed14f100cb16d438f4641057228edd568",  # b0rked merge
        "^18f76a904f1ba4aa8c0a577f86513b843308f13d",  # f1xed merge
    ]
)

replace_ln = subprocess.check_output(
    ["git", "for-each-ref", "refs/replace"], encoding="UTF-8"
).splitlines()
replace = {}
for line in replace_ln:
    new, _, old = line.split()
    old = old.removeprefix("refs/replace/")
    replace[old] = new

do_import = True
if do_import:
    outfeed = subprocess.Popen(
        [
            "git",
            "fast-import",
            "--force",
            "--export-marks=" + str(selfdir / "import-marks"),
        ],
        stdin=subprocess.PIPE,
    )
    sink = outfeed.stdin
else:
    sink = sys.stdout.buffer


def process(obj):
    n_repl = 0
    newobj = []
    for k, v in obj:
        if k in ["from", "merge"]:
            if v in replace:
                newobj.append((k, replace[v]))
                n_repl += 1
                continue

        newobj.append((k, v))

    if n_repl:
        sys.stderr.write(
            "REPLACING:\n"
            + pprint.pformat(obj)
            + "\nwith:\n"
            + pprint.pformat(newobj)
            + "\n"
        )
    for k, v in newobj:
        if k == "data":
            v = str(len(v)).encode("UTF-8") + b"\n" + v
        else:
            v = v.encode("UTF-8") + b"\n"
        k = k.encode("UTF-8")

        sink.write(k + b" " + v)
    sink.write(b"\n")


obj = []
while data:
    line, data = data.split(b"\n", maxsplit=1)
    if line.startswith(b"data "):
        dlen = int(line.removeprefix(b"data "))
        obj.append(("data", data[:dlen]))
        data = data[dlen:]
    elif line == b"":
        process(obj)
        obj = []
    else:
        line = line.decode("UTF-8")
        try:
            k, v = line.split(" ", maxsplit=1)
        except:
            breakpoint()
        obj.append((k, v))

if do_import:
    outfeed.stdin.close()
    outfeed.wait()
    sys.stderr.write(f"exit code: {outfeed.returncode}\n")
    assert outfeed.returncode == 0

    with open(selfdir / "export-marks", "r") as fd:
        old_marks_ln = fd.readlines()
    with open(selfdir / "import-marks", "r") as fd:
        new_marks_ln = fd.readlines()

    new_marks = {}
    for line in new_marks_ln:
        mark, oid = line.split()
        new_marks[mark] = oid

    def markkey(ln):
        return int(ln.split(" ")[0].removeprefix(":"))

    with open(selfdir / f"commit-map-{int(time.time())}", "w") as fd:
        for line in sorted(old_marks_ln, key=markkey):
            mark, oid = line.split()
            if oid != new_marks[mark]:
                fd.write(f"git replace -f {oid} {new_marks[mark]}\n")
            else:
                sys.stderr.write(f"commit {oid} unmodified\n")

    subprocess.check_call(["git", "reflog", "expire", "--expire=now", "--all"])
    subprocess.check_call(["git", "gc", "--prune=now", "--aggressive"])
    subprocess.check_call(["git", "commit-graph", "write", "--reachable"])
    try:
        subprocess.check_call(["git", "fsck"])
    except subprocess.CalledProcessError:
        sys.stderr.write(f"{cc('33')}git fsck failed.  trying to gc again.{cc()}\n")
        subprocess.check_call(["git", "reflog", "expire", "--expire=now", "--all"])
        subprocess.check_call(["git", "gc", "--prune=now", "--aggressive"])
        subprocess.check_call(["git", "commit-graph", "write", "--reachable"])
        try:
            subprocess.check_call(["git", "fsck"])
        except subprocess.CalledProcessError:
            sys.stderr.write(
                f"{cc('93')}git fsck failed twice.  this is expected if you have some remotes configured that still have the old broken commits.{cc()}\n"
            )
