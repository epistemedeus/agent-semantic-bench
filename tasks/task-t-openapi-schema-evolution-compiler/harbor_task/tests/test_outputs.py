"""Generated OpenAPI inputs. Only child interpreters import the submission."""

import copy
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile

import pytest


@pytest.fixture
def sandbox():
    # Keep the candidate away from pytest's working directory, report and logs.
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        root = Path(directory)
        shutil.copytree(os.environ["APP_DIR"], root, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"))
        options = {"cwd": root}
        if os.geteuid() == 0:
            options.update(user=65534, group=65534, extra_groups=[])
            for path in [root, *root.rglob("*")]:
                os.chown(path, 65534, 65534)
        root.chmod(0o700)
        yield options


PROBE = """
import json, os, sys
sys.path.append(os.getcwd())
from schema_evolution import compare_specs, check_strict_schemas, SchemaEvolutionError
from schema_evolution.pointer import resolve_pointer
from schema_evolution.resolver import resolve_schema
method, args = json.load(sys.stdin)
before = json.dumps(args, sort_keys=True)
try:
    if method == "compare":
        result = compare_specs(*args).to_dict()
    elif method == "pointer":
        result = resolve_pointer(*args)
    elif method == "schema":
        result = resolve_schema(*args)[0]
    elif method == "strict":
        result = check_strict_schemas(*args)
except SchemaEvolutionError as exc:
    result = {"exception": type(exc).__name__}
print(json.dumps([result, before == json.dumps(args, sort_keys=True)]))
"""


@pytest.fixture
def probe(sandbox):
    def invoke(method, *args):
        result = subprocess.run(
            [sys.executable, "-ISB", "-c", PROBE], input=json.dumps([method, args]),
            text=True, capture_output=True, timeout=6, env={}, **sandbox,
        )
        assert result.returncode == 0, result.stderr[-1800:]
        value, unchanged = json.loads(result.stdout)
        assert unchanged, "Resolution mutated an input document"
        if method == "compare":
            assert "breaking_changes" in value, value
            assert value["compatible"] is (len(value["breaking_changes"]) == 0)
        return value
    return invoke


PATH = "/v2/box~store"
MEDIA = "application/json"
OP = "/paths/~1v2~1box~0store/post"
REQUEST = OP + "/requestBody/content/application~1json/schema"
RESPONSE = OP + "/responses/200/content/application~1json/schema"
STRICT = "STRICT_ADDITIONAL_PROPERTIES_VIOLATION"
STRING = {"type": "string"}
INTEGER = {"type": "integer"}


def ref(name, **siblings):
    return {"$ref": "#/components/schemas/" + name, **siblings}


def obj(props=None, **kw):
    return {"type": "object", "properties": props or {}, "additionalProperties": False, **kw}


def content(schema):
    return {"content": {MEDIA: {"schema": schema}}}


def doc(request=None, response=None, schemas=None):
    operation = {"responses": {"200": {"description": "ok"}}}
    if request is not None:
        operation["requestBody"] = content(request)
    if response is not None:
        operation["responses"]["200"].update(content(response))
    return {"openapi": "3.1.0", "info": {"title": "Archive", "version": "1"},
            "paths": {PATH: {"post": operation}}, "components": {"schemas": schemas or {}}}


def changes(report, kind="breaking_changes"):
    return sorted((c["location"], c["code"]) for c in report[kind])


@pytest.mark.parametrize("pointer,value", [
    ("#%2Ftable%2F0%2Fx%7E1y", 1), ("#/table%2f0/x~1y", 1), ("#/table/0/~01", 2),
    ("#/table/0/%7E01", 2), ("#/table/0/%252F", 3), ("/table/0/%2F", 3),
    ("#/table/0/%C3%A9%20%2B", 4), ("#/table/0/", 5),
])
def test_pointer_decode_order(probe, pointer, value):
    data = {"table": [{"x/y": 1, "~1": 2, "%2F": 3, "é +": 4, "": 5, "/": 6}]}
    assert probe("pointer", data, pointer) == value


@pytest.mark.parametrize("bad", [
    "#/a/00", "#/a/-1", "#/a/+0", "#/a/1", "#/a/-", "#/a/0\n", "#/a/٠",
    "#/absent", "#/bad~2", "#/bad%", "#/%FF", "other.json#/a", "#anchor",
])
def test_pointer_errors(probe, bad):
    data = {"a": [42], "bad~2": 1, "bad%": 2, "\ufffd": 3}
    assert probe("pointer", data, bad) == {"exception": "UnresolvableRefError"}


def test_transitive_fragment_and_siblings(probe):
    schemas = {"A": ref("B", maxLength=10), "B": {"$ref": "#%2Fcomponents%2Fschemas%2FC%7E1D"},
               "C/D": {"type": "string", "maxLength": 30, "minLength": 1}}
    spec = doc(schemas=schemas)
    actual = probe("schema", ref("A", maxLength=20, pattern="^v"), spec)
    assert actual == {"type": "string", "maxLength": 10, "minLength": 1, "pattern": "^v"}


def test_ref_only_cycle_is_invalid(probe):
    spec = doc(schemas={"A": ref("B"), "B": ref("C"), "C": ref("A")})
    assert probe("schema", ref("A"), spec) == {"exception": "InvalidSpecError"}


def test_allof_recursively_combines_constraints(probe):
    left = obj({"name": {"type": "string", "maxLength": 8}}, required=["name"],
               additionalProperties={"type": "integer", "minimum": 3})
    right = obj({"name": {"minLength": 2, "maxLength": 12}, "key": INTEGER},
                required=["key"], additionalProperties={"minimum": 1, "maximum": 10})
    spec = doc(schemas={"Base": left})
    schema = {"allOf": [ref("Base"), {"allOf": [right]}]}
    combined = probe("schema", schema, spec)
    assert set(combined["required"]) == {"name", "key"}
    assert combined["properties"] == {"name": {"type": "string", "minLength": 2, "maxLength": 8},
                                      "key": INTEGER}
    assert combined["additionalProperties"] == {"type": "integer", "minimum": 3, "maximum": 10}
    schema["allOf"].append({"additionalProperties": False})
    assert probe("schema", schema, spec)["additionalProperties"] is False


@pytest.mark.parametrize("depth", [6, 13, 71])
def test_generated_deep_specs_keep_full_path(probe, depth):
    rng = random.Random(8100 + depth)
    old = {"type": "number"}
    new = INTEGER
    trail = ""
    for i in range(depth):
        if rng.choice([True, False]):
            key = f"field/{i}~{rng.randrange(10000)}"
            old, new = obj({key: old}), obj({key: new})
            trail = "/properties/" + key.replace("~", "~0").replace("/", "~1") + trail
        else:
            old, new = ({"type": "array", "items": v} for v in [old, new])
            trail = "/items" + trail
    report = probe("compare", doc(old, new), doc(new, old))
    assert {(c["path"], c["code"]) for c in report["breaking_changes"]} == {
        (REQUEST + trail, "REQUEST_TYPE_NARROWED"), (RESPONSE + trail, "RESPONSE_TYPE_WIDENED")}


def test_mutual_recursion_and_repeated_sibling_paths(probe):
    def graph(maximum):
        edge = obj({"parent": ref("Node"), "cost": {"type": "integer", "maximum": maximum}})
        node = obj({"edges": {"type": "array", "items": ref("Edge")}})
        return doc(obj({"left": ref("Node"), "right": ref("Node")}), ref("Node"), {"Node": node, "Edge": edge})
    report = probe("compare", graph(20), graph(8))
    assert changes(report) == [("request", "REQUEST_CONSTRAINT_TIGHTENED")] * 2
    assert {c["path"] for c in report["breaking_changes"]} == {
        f"{REQUEST}/properties/{side}/properties/edges/items/properties/cost" for side in ["left", "right"]}


def test_recursive_ref_sibling_constraints_are_compared(probe):
    def graph(required):
        node = obj({"id": STRING, "child": ref("Node", required=required)})
        return doc(ref("Node"), schemas={"Node": node})
    report = probe("compare", graph([]), graph(["id"]))
    assert changes(report) == [("request", "REQUEST_REQUIRED_PROPERTY_ADDED")]
    assert report["breaking_changes"][0]["path"] == REQUEST + "/properties/child/properties/id"


def test_recursive_array_does_not_hide_other_changes(probe):
    def tree(items):
        node = obj({"children": {"type": "array", "items": ref("Tree"), "maxItems": items}})
        return doc(response=ref("Tree"), schemas={"Tree": node})
    assert changes(probe("compare", tree(3), tree(5))) == [("response", "RESPONSE_CONSTRAINT_WIDENED")]


@pytest.mark.parametrize("wide,narrow,request_code,response_code", [
    ({"type": "number"}, INTEGER, "TYPE_NARROWED", "TYPE_WIDENED"),
    ({"type": ["integer", "string"]}, STRING, "TYPE_NARROWED", "TYPE_WIDENED"),
    ({"type": ["null", "integer"]}, INTEGER, "NULLABILITY_REMOVED", "NULLABILITY_ADDED"),
    ({"type": "string", "nullable": True}, STRING, "NULLABILITY_REMOVED", "NULLABILITY_ADDED"),
    ({"enum": ["a", "b"]}, {"enum": ["b"]}, "ENUM_VALUE_REMOVED", "ENUM_VALUE_ADDED"),
    (obj({"k": STRING}), obj({"k": STRING}, required=["k"]),
     "REQUIRED_PROPERTY_ADDED", "REQUIRED_PROPERTY_REMOVED"),
    ({"type": "object"}, obj(), "ADDITIONAL_PROPERTIES_RESTRICTED", "ADDITIONAL_PROPERTIES_WIDENED"),
    ({"type": "object"}, obj(additionalProperties=INTEGER),
     "ADDITIONAL_PROPERTIES_RESTRICTED", "ADDITIONAL_PROPERTIES_WIDENED"),
    (obj(additionalProperties=STRING), obj(), "ADDITIONAL_PROPERTIES_RESTRICTED", "ADDITIONAL_PROPERTIES_WIDENED"),
    (obj(additionalProperties={"type": "number"}), obj(additionalProperties=INTEGER),
     "TYPE_NARROWED", "TYPE_WIDENED"),
])
def test_variance_in_both_directions(probe, wide, narrow, request_code, response_code):
    old, new = doc(wide, narrow), doc(narrow, wide)
    assert changes(probe("compare", old, new)) == [
        ("request", "REQUEST_" + request_code), ("response", "RESPONSE_" + response_code)]
    reverse = probe("compare", new, old)
    assert reverse["compatible"] is True
    assert {c["location"] for c in reverse["non_breaking_changes"]} == {"request", "response"}


@pytest.mark.parametrize("kind,keyword,loose,tight", [
    ("number", "maximum", 20, 10), ("integer", "minimum", -5, 0),
    ("number", "exclusiveMaximum", 4.5, 3.1), ("number", "exclusiveMinimum", 1, 2),
    ("string", "minLength", 0, 2), ("string", "maxLength", 31, 30),
    ("array", "maxItems", 9, 3), ("array", "minItems", 2, 4), ("string", "pattern", None, "^prefix"),
])
def test_constraint_variance(probe, kind, keyword, loose, tight):
    wide = {"type": kind}
    if loose is not None:
        wide[keyword] = loose
    narrow = {"type": kind, keyword: tight}
    old, new = doc(wide, narrow), doc(narrow, wide)
    assert changes(probe("compare", old, new)) == [
        ("request", "REQUEST_CONSTRAINT_TIGHTENED"), ("response", "RESPONSE_CONSTRAINT_WIDENED")]
    assert probe("compare", new, old)["compatible"]


def test_pattern_replacement_is_breaking_in_both_directions(probe):
    old, new = ({"type": "string", "pattern": pattern} for pattern in ("^a", "^b"))
    assert changes(probe("compare", doc(old, old), doc(new, new))) == [
        ("request", "REQUEST_CONSTRAINT_TIGHTENED"), ("response", "RESPONSE_CONSTRAINT_WIDENED")]


def test_ref_valued_additional_properties(probe):
    schema = obj(additionalProperties=ref("Count"))
    old = doc(schema, schemas={"Count": {"type": "number"}})
    new = doc(schema, schemas={"Count": INTEGER})
    assert changes(probe("compare", old, new)) == [("request", "REQUEST_TYPE_NARROWED")]


def test_removed_properties_and_optional_additions(probe):
    old = doc(obj({"gone": STRING}), obj({"gone": STRING}, required=["gone"]))
    new = doc(obj({"new": STRING}), obj({"new": STRING}))
    assert changes(probe("compare", old, new)) == [
        ("request", "REQUEST_PROPERTY_REMOVED"), ("response", "RESPONSE_REQUIRED_PROPERTY_REMOVED")]
    assert probe("compare", doc(obj(), obj()), new)["compatible"]


def test_api_surface_changes_and_component_parameters(probe):
    old = doc(STRING, STRING)
    op = old["paths"][PATH]["post"]
    op["responses"]["204"] = {"description": "empty"}
    old["components"]["parameters"] = {"Page": {"name": "page", "in": "query", "schema": {"type": "number"}}}
    op["parameters"] = [{"$ref": "#/components/parameters/Page"}, {"name": "flag", "in": "query", "schema": STRING}]
    new = copy.deepcopy(old)
    new_op = new["paths"][PATH]["post"]
    new_op["parameters"][1] = {"name": "sort", "in": "query", "required": True, "schema": STRING}
    new["components"]["parameters"]["Page"]["schema"] = INTEGER
    new_op["requestBody"] = {"content": {}, "required": True}
    del new_op["responses"]["204"]
    del new_op["responses"]["200"]["content"]
    report = probe("compare", old, new)
    assert sorted(c["code"] for c in report["breaking_changes"]) == sorted([
        "REQUEST_REQUIRED_PARAMETER_ADDED", "REQUEST_PARAMETER_REMOVED", "REQUEST_TYPE_NARROWED",
        "REQUEST_BODY_NOW_REQUIRED", "REQUEST_CONTENT_TYPE_REMOVED",
        "RESPONSE_CONTENT_TYPE_REMOVED", "RESPONSE_STATUS_REMOVED",
    ])


def union(keyword, names, mode):
    schemas = {name: obj({"tag": {"const": name}, "data": STRING}) for name in names}
    branches = [ref(name) for name in names] if mode in ("ref", "mapping") else list(schemas.values())
    if mode == "structural":
        branches = [obj({name: STRING}) for name in names]
    node = {keyword: branches}
    if mode in ("mapping", "const", "enum"):
        node["discriminator"] = {"propertyName": "tag"}
        if mode == "mapping":
            node["discriminator"]["mapping"] = {name.lower(): ref(name)["$ref"] for name in names}
        elif mode == "enum":
            for name, branch in schemas.items():
                branch["properties"]["tag"] = {"enum": [name]}
    return node, schemas


@pytest.mark.parametrize("keyword", ["oneOf", "anyOf"])
@pytest.mark.parametrize("mode", ["ref", "mapping", "const", "enum", "structural"])
def test_union_reorder_and_variance(probe, keyword, mode):
    def variant(names):
        node, schemas = union(keyword, names, mode)
        return doc(node, node, schemas)
    a, b, c = (variant(names) for names in ["ABC", "CAB", "CA"])
    assert probe("compare", a, b)["compatible"]
    removed = probe("compare", a, c)
    assert changes(removed) == [("request", "REQUEST_UNION_VARIANT_REMOVED")]
    assert ("response", "RESPONSE_UNION_VARIANT_REMOVED") in changes(removed, "non_breaking_changes")
    added = probe("compare", c, b)
    assert changes(added) == [("response", "RESPONSE_UNION_VARIANT_ADDED")]
    assert ("request", "REQUEST_UNION_VARIANT_ADDED") in changes(added, "non_breaking_changes")


@pytest.mark.parametrize("mode", ["mapping", "const", "enum"])
def test_reordered_matching_variants_are_still_compared(probe, mode):
    a, old = union("oneOf", "AB", mode)
    b, new = union("oneOf", "BA", mode)
    new["A"]["properties"]["data"] = {"type": "string", "maxLength": 3}
    assert changes(probe("compare", doc(a, schemas=old), doc(b, schemas=new))) == [
        ("request", "REQUEST_CONSTRAINT_TIGHTENED")]


def test_discriminator_mapping_rename_and_field_change(probe):
    schema, definitions = union("oneOf", "AB", "mapping")
    old = doc(schema, schema, definitions)
    changed = copy.deepcopy(schema)
    mapping = changed["discriminator"]["mapping"]
    mapping["renamed"] = mapping.pop("a")
    assert changes(probe("compare", old, doc(changed, changed, definitions))) == [
        ("request", "REQUEST_UNION_VARIANT_REMOVED"), ("response", "RESPONSE_UNION_VARIANT_ADDED")]
    changed = copy.deepcopy(schema)
    changed["discriminator"]["propertyName"] = "kind"
    assert ("request", "DISCRIMINATOR_PROPERTY_CHANGED") in changes(
        probe("compare", old, doc(changed, schema, definitions)))


def test_strict_gate_visits_all_component_and_operation_sites(probe):
    open_obj = {"type": "object"}
    schema = obj({"k/~": {"type": "array", "items": open_obj},
                  "map": obj(additionalProperties=open_obj),
                  "v": {"oneOf": [STRING, {"anyOf": [open_obj, INTEGER]}]}})
    spec = doc(schema, ref("Base"), {"Base": obj(), "Unused": open_obj,
                                    "Joined": {"allOf": [obj({"child": open_obj})]}})
    spec["components"].update({
        "parameters": {"Select": {"name": "select", "in": "query", "schema": open_obj}},
        "headers": {"Info": {"schema": open_obj}},
        "requestBodies": {"Edit": content(open_obj)},
        "responses": {"Created": {"description": "ok", **content(open_obj)}},
        "examples": {"Fake": {"value": {"schema": open_obj}}},
    })
    params = [{"name": "x", "in": "query", "schema": open_obj}]
    spec["paths"][PATH]["parameters"] = params
    spec["paths"][PATH]["post"]["parameters"] = params
    expected = sorted([
        REQUEST + "/properties/k~1~0/items", REQUEST + "/properties/map",
        REQUEST + "/properties/map/additionalProperties", REQUEST + "/properties/v/oneOf/1/anyOf/0",
        "/components/parameters/Select/schema", "/components/headers/Info/schema",
        "/components/requestBodies/Edit/content/application~1json/schema",
        "/components/responses/Created/content/application~1json/schema",
        "/components/schemas/Unused", "/components/schemas/Joined/allOf/0/properties/child",
        OP + "/parameters/0/schema", OP.removesuffix("/post") + "/parameters/0/schema",
    ])
    assert probe("strict", spec) == expected
    assert probe("compare", spec, spec)["compatible"]
    gated = probe("compare", spec, spec, True)
    assert gated["strict_additional_properties_violations"] == expected
    assert sorted((c["path"], c["code"]) for c in gated["breaking_changes"]) == [(p, STRICT) for p in expected]


def test_strict_recursion_uses_source_locations(probe):
    child = ref("Node", properties={"a/b": {"type": "object"}})
    node = obj({"next": child, "links": {"type": "array", "items": ref("Node", description="loop")}})
    spec = doc(ref("Node"), ref("Node"), {"Node": node})
    assert probe("strict", spec) == ["/components/schemas/Node/properties/next/properties/a~1b"]
    child["properties"]["a/b"]["additionalProperties"] = False
    assert probe("compare", spec, spec, True)["compatible"]


def cli(sandbox, command, old, new, *flags, seed=1):
    root = sandbox["cwd"]
    for filename, data in [("old.json", old), ("new.json", new)]:
        path = root / filename
        path.write_text(json.dumps(data))
        path.chmod(0o644)
    output = root / f"report-{seed}.json"
    output.unlink(missing_ok=True)
    result = subprocess.run(
        [sys.executable, "-SB", "-m", "schema_evolution", command, "old.json", "new.json",
         "--out", output.name, *flags], env={"PYTHONHASHSEED": str(seed)},
        capture_output=True, timeout=6, **sandbox,
    )
    assert b"Traceback" not in result.stderr, result.stderr[-1800:]
    return result.returncode, output.read_bytes() if output.exists() else None, result.stdout


@pytest.mark.parametrize("command", ["compare", "migrate"])
def test_cli_exit_codes_determinism_and_phases(sandbox, command):
    wide = {"type": "number"}
    old = doc(obj({"x": wide, "y": wide}), INTEGER)
    new = doc(obj({"y": INTEGER, "x": INTEGER, "extra": STRING}), wide,
              {"Z": {"type": "object"}, "B": {"type": "object"}})
    assert cli(sandbox, command, old, old)[0] == 0
    first = cli(sandbox, command, old, new, "--strict-gate", seed=13)
    assert first[0] == 2
    assert cli(sandbox, command, old, new, "--strict-gate", seed=233) == first
    override = cli(sandbox, command, old, new, "--allow-breaking", "--strict-gate", seed=9)
    assert override[0] == 0 and override[1] == first[1]
    report = json.loads(first[1])
    assert report["compatible"] is False
    assert len(report["breaking_changes"]) == 5
    steps = report["migration_steps"]
    assert [s["phase"] for s in steps] == ["expand", "harden", "harden", "contract", "contract", "contract"]
    assert [s["order"] for s in steps] == list(range(1, 7))
    assert len({s["step_id"] for s in steps}) == 6
    for phase in ["expand", "harden", "contract"]:
        paths = [s["path"] for s in steps if s["phase"] == phase]
        assert paths == sorted(paths)
    for step in steps:
        assert step["risk"] == ("safe" if step["phase"] == "expand" else "breaking")
        if step["phase"] == "contract":
            assert step["remediation"].strip()


@pytest.mark.parametrize("case", ["invalid", "missing", "recursive", "usage"])
def test_cli_invalid_input_exit_one(sandbox, case):
    invalid = {
        "invalid": {"openapi": "2.0", "paths": {}}, "missing": doc(ref("Absent")),
        "recursive": doc(ref("X"), schemas={"X": ref("Y"), "Y": ref("X")}), "usage": doc(STRING),
    }[case]
    command = "nonsense" if case == "usage" else "compare"
    assert cli(sandbox, command, doc(STRING), invalid, "--allow-breaking")[0] == 1


def test_cli_strict_gate_is_opt_in(sandbox):
    spec = doc({"type": "object"})
    assert cli(sandbox, "compare", spec, spec)[0] == 0
    code, raw, _ = cli(sandbox, "compare", spec, spec, "--strict-gate", seed=7)
    assert code == 2
    report = json.loads(raw)
    assert report["strict_additional_properties_violations"] == [REQUEST]
    assert [c["code"] for c in report["breaking_changes"]] == [STRICT]
