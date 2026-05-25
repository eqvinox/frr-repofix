import sys
import os
import pprint
import subprocess
import time
from pathlib import Path

selfdir = Path(os.path.dirname(os.path.abspath(__file__)))

if not os.path.exists(".git"):
    sys.stderr.write("must execute this in a git root\n")
    sys.exit(1)

with open(selfdir / "new-commits", "rb") as newfd:
    subprocess.check_call(["git", "fast-import"], stdin=newfd)

data = subprocess.check_output([
    "git", "fast-export", "--signed-tags=warn-strip", "--signed-commits=warn-strip",
    "-M", "-C", "--no-data", "--reference-excluded-parents", "--show-original-ids", "--tag-of-filtered-object=drop",
    "--export-marks=" + str(selfdir / "export-marks"),
    "refs/heads/master",

    "refs/tags/base_10.6",
    "refs/tags/docker/10.6.0",
    "refs/tags/docker/10.6.1",
    "refs/tags/frr-10.6.0",
    "refs/tags/frr-10.6.0-dev",
    "refs/tags/frr-10.6.0-rc1",
    "refs/tags/frr-10.6.1",

    "refs/tags/frr-10.7.0-dev",
    # may need to add more tags here... or autodetect...

    "^a9c02bfed14f100cb16d438f4641057228edd568",    # b0rked merge
    "^18f76a904f1ba4aa8c0a577f86513b843308f13d",    # f1xed merge
])

#with open(selfdir + "/export", "rb") as fd:
#    data = fd.read()

replace_ln = subprocess.check_output(["git", "for-each-ref", "refs/replace"], encoding="UTF-8").splitlines()
replace = {}
for line in replace_ln:
    new, _, old = line.split()
    old = old.removeprefix("refs/replace/")
    replace[old] = new

#orig_ids = {}
#marks = []

do_import = True
if do_import:
    outfeed = subprocess.Popen([
        "git", "fast-import", "--force",
        "--export-marks=" + str(selfdir / "import-marks"),
    ],
        stdin=subprocess.PIPE,
    )
    sink = outfeed.stdin
else:
    sink = sys.stdout.buffer

def process(obj):
    #orig_id = None
    #mark = None
    n_repl = 0
    newobj = []
    for k, v in obj:
        if k in ["from", "merge"]:
            if v in replace:
                newobj.append((k, replace[v]))
                n_repl += 1
                continue
        #if k == "original-oid":
        #    assert orig_id is None
        #    orig_id = v
        #if k == "mark":
        #    assert mark is None
        #    mark = v

        newobj.append((k, v))

    #assert orig_id is not None
    #if mark is not None:
    #    orig_ids[orig_id] = mark
    #    marks.append(mark)

    if n_repl:
        sys.stderr.write("REPLACING:\n" + pprint.pformat(obj) + "\nwith:\n" + pprint.pformat(newobj) + "\n")
    for k, v in newobj:
        if k == "data":
            v = str(len(v)).encode("UTF-8") + b"\n" + v
        else:
            v = v.encode("UTF-8") + b"\n"
        k = k.encode("UTF-8")

        sink.write(k + b" " + v)
    sink.write(b"\n")
    #if mark is not None:
    #    sys.stdout.buffer.write(b"get-mark " + mark.encode("UTF-8") + b"\n")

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
    try:
        subprocess.check_call(["git", "fsck"])
    except subprocess.CalledProcessError:
        sys.stderr.write("git fsck failed.  trying to gc again.\n")
        subprocess.check_call(["git", "reflog", "expire", "--expire=now", "--all"])
        subprocess.check_call(["git", "gc", "--prune=now", "--aggressive"])
        try:
            subprocess.check_call(["git", "fsck"])
        except subprocess.CalledProcessError:
            sys.stderr.write("git fsck failed twice.  this is expected if you have some remotes configured that still have the old broken commits.\n")
