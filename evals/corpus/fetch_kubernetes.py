"""Download the Kubernetes docs pages used as the eval corpus and convert them to plain
Markdown. Only needed to change the corpus: the result is committed, because the golden
questions quote it word for word.

Run from the repo root: python3 evals/corpus/fetch_kubernetes.py
"""

import re
import urllib.request
from functools import lru_cache
from pathlib import Path

COMMIT = "9ae9a382993e4ff3809b32d7882189455fd7ec24"  # 2026-12-13
BASE = f"https://raw.githubusercontent.com/kubernetes/website/{COMMIT}"
TARGET = Path(__file__).parent / "kubernetes"

PAGES = """
architecture/controller
architecture/garbage-collection
architecture/leases
architecture/nodes
configuration/configmap
configuration/manage-resources-containers
overview/working-with-objects/finalizers
overview/working-with-objects/labels
overview/working-with-objects/names
overview/working-with-objects/namespaces
overview/working-with-objects/owners-dependents
scheduling-eviction/api-eviction
scheduling-eviction/kube-scheduler
scheduling-eviction/node-pressure-eviction
scheduling-eviction/pod-priority-preemption
scheduling-eviction/taint-and-toleration
services-networking/cluster-ip-allocation
services-networking/dns-pod-service
services-networking/endpoint-slices
services-networking/network-policies
services-networking/service-traffic-policy
storage/dynamic-provisioning
storage/ephemeral-volumes
storage/storage-classes
storage/volume-snapshots
workloads/autoscaling/horizontal-pod-autoscale
workloads/controllers/cron-jobs
workloads/controllers/daemonset
workloads/controllers/replicaset
workloads/controllers/statefulset
workloads/controllers/ttlafterfinished
workloads/pods/disruptions
workloads/pods/init-containers
workloads/pods/pod-lifecycle
workloads/pods/pod-qos
workloads/pods/probes
workloads/pods/sidecar-containers
""".split()

HEADINGS = {"whatsnext": "What's next", "prerequisites": "Before you begin"}
NOTICES = {"note": "Note", "caution": "Caution", "warning": "Warning"}


@lru_cache
def fetch(path: str) -> str:
    with urllib.request.urlopen(f"{BASE}/{path}", timeout=30) as response:
        return response.read().decode("utf-8")


def front_matter(text: str) -> tuple[dict[str, str], str]:
    _, header, body = text.split("---\n", 2)
    fields = re.findall(r"^(\w+): *(.+)$", header, re.MULTILINE)
    return {key: value.strip("\"' ") for key, value in fields}, body


@lru_cache
def glossary(term: str) -> tuple[str, str, str]:
    """Return (name, first paragraph, the rest)."""
    fields, body = front_matter(fetch(f"content/en/docs/reference/glossary/{term}.md"))
    short, _, rest = body.partition("<!--more-->")
    return fields["title"], short.strip(), rest.strip()


@lru_cache
def current_version() -> str:
    return re.search(r'^version = "v([\d.]+)"', fetch("hugo.toml"), re.MULTILINE)[1]


def version(name: str, offset: str) -> str:
    major, minor = current_version().split(".")
    steps = {"currentVersion": 0, "latestVersion": 0, "currentVersionAddMinor": int(offset or 0)}
    if name not in steps:
        raise ValueError(f"unknown skew {name}")
    return f"{major}.{int(minor) + steps[name]}"


def shortcode(match: re.Match[str]) -> str:
    closing, name, rest = match["close"], match["name"], match["rest"]
    args = dict(re.findall(r'([\w-]+) *= *"([^"]*)"', rest))
    words = re.sub(r'[\w-]+ *= *"[^"]*"', "", rest).replace('"', " ").split()
    if name in NOTICES:
        return "" if closing else f"**{NOTICES[name]}:** "
    if closing or name in ("tabs", "table", "mermaid"):
        return f"\n{args['caption']}\n" if "caption" in args else ""
    match name:
        case "glossary_tooltip":
            return args.get("text") or glossary(args["term_id"])[0]
        case "glossary_definition":
            _, short, more = glossary(args["term_id"])
            text = {"short": short, "long": more, "all": f"{short}\n\n{more}"}[args["length"]]
            if "prepend" in args:
                text = f"{args['prepend']} {text[0].lower()}{text[1:]}"
            return convert(text)
        case "feature-state":
            if "state" in args:
                number = args["for_k8s_version"].removeprefix("v")
                return f"FEATURE STATE: Kubernetes v{number} [{args['state']}]"
            return ""
        case "code_sample" | "code":
            path = args["file"]
            return f"```\n{fetch(f'content/en/examples/{path}').strip()}\n```"
        case "heading":
            return HEADINGS[words[0]]
        case "skew":
            return version(words[0], words[1] if len(words) > 1 else "")
        case "param":
            return f"v{current_version()}" if words[0] == "version" else words[0]
        case "api-reference":
            return f"the {args['page'].rsplit('/', 1)[-1]} API reference"
        case "tab":
            return f"**{args['name']}**\n"
        case "figure":
            return args.get("caption", "")
    raise ValueError(f"unknown shortcode: {match[0]}")


SHORTCODE = re.compile(r"\{\{[<%] *(?P<close>/?) *(?P<name>[\w-]+)(?P<rest>.*?)/? *[>%]\}\}", re.S)


def convert(text: str) -> str:
    text = re.sub(r"\{\{< *(comment|mermaid) *>\}\}.*?\{\{< */\1 *>\}\}", "", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = SHORTCODE.sub(shortcode, text)
    text = re.sub(r" *\{#[\w.-]+\}$", "", text, flags=re.MULTILINE)  # heading anchors
    text = re.sub(r"\[([^\]]+)\]\((?:[^()\s]|\([^)]*\))*\)", r"\1", text)  # links
    text = re.sub(r"[ \t]+$", "", text, flags=re.MULTILINE)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def main() -> None:
    TARGET.mkdir(exist_ok=True)
    for page in PAGES:
        fields, body = front_matter(fetch(f"content/en/docs/concepts/{page}.md"))
        path = TARGET / f"{page.rsplit('/', 1)[-1]}.md"
        path.write_text(f"# {fields['title']}\n\n{convert(body)}\n", encoding="utf-8")
    (TARGET.parent / "README.md").write_text(
        "# Eval corpus\n\n"
        f"`kubernetes/` holds {len(PAGES)} pages from the [Kubernetes documentation]"
        f"(https://github.com/kubernetes/website/tree/{COMMIT}/content/en/docs/concepts), "
        "Copyright The Kubernetes Authors, licensed under "
        "[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). They were converted to "
        "plain Markdown by `fetch_kubernetes.py`: site markup, links, and diagrams were "
        "removed, and example files were inlined.\n"
    )


if __name__ == "__main__":
    main()
