"""The hylo presets: one core text, an interaction block and an organization block, joined by
scripts/compose_presets.py; the science skills assume no organization, and delegation holds how work is shared."""
import importlib.util
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("compose_presets", ROOT / "scripts" / "compose_presets.py")
compose = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compose)

SKILLS = sorted(d.name for d in (ROOT / "skills").iterdir() if (d / "SKILL.md").is_file())


def _preset(interaction, organization):
    return yaml.safe_load((ROOT / "hylo" / f"{interaction}-{organization}.yaml").read_text())


def test_the_presets_and_agents_md_are_up_to_date():
    stale = [p for p, t in compose.outputs().items() if not p.is_file() or p.read_text() != t]
    assert not stale, f"run scripts/compose_presets.py: {stale}"


def test_every_preset_joins_the_core_its_interaction_and_its_organization():
    for i in compose.INTERACTIONS:
        for o in compose.ORGANIZATIONS:
            prompt = _preset(i, o)["root"]["role_prompt"]
            assert prompt.startswith(compose.block("harness") + "\n" + compose.core()), (i, o)
            assert compose.block(f"interaction-{i}") in prompt and compose.block(f"organization-{o}") in prompt
            for other in compose.INTERACTIONS:
                if other != i:
                    assert compose.block(f"interaction-{other}") not in prompt


def test_the_organizations_set_their_limits_and_ceilings():
    for i in compose.INTERACTIONS:
        solo, duo, team = (_preset(i, o) for o in ("solo", "duo", "team"))
        assert solo["runtime"]["max_depth"] == 0 and solo["toolbase"]["loadout"] == "phenomaton-solo"
        assert duo["runtime"]["max_workers"] == 1 and duo["runtime"]["max_depth"] == 1
        assert team["runtime"]["max_depth"] > 1 and team["toolbase"]["loadout"] == "phenomaton"
        for p in (solo, duo, team):
            assert p["toolbase"]["authority"] == "loadout" and list(p["root"]["toolkits"]) == ["phenomaton"]
        assert "delegation" not in solo["root"]["toolkits"]["phenomaton"]["skills"]


def test_the_solo_loadout_is_the_default_without_delegation():
    d = yaml.safe_load((ROOT / ".toolbase" / "loadouts" / "phenomaton.yaml").read_text())
    r = yaml.safe_load((ROOT / ".toolbase" / "loadouts" / "phenomaton-solo.yaml").read_text())
    assert r["versions"] == d["versions"]
    assert r["toolkits"]["heptapod"]["bundles"] == d["toolkits"]["heptapod"]["bundles"]
    assert "assay" in SKILLS and "delegation" in SKILLS
    assert r["toolkits"]["phenomaton"]["skills"]["enabled"] == [s for s in SKILLS if s != "delegation"]


def test_the_core_names_the_assay_and_no_organization():
    core = compose.core()
    assert "phenomaton__assay" in core
    for word in ("helper", "worker", "spawn", "Spawn"):
        assert word not in core, word


def test_only_delegation_tells_an_agent_how_to_return_results_to_a_parent():
    for s in SKILLS:
        text = (ROOT / "skills" / s / "SKILL.md").read_text()
        if s != "delegation":
            assert "**Returning your results.**" not in text, s
            assert "## Delegation" not in text, s
    assert "**Returning your results.**" in (ROOT / "skills" / "delegation" / "SKILL.md").read_text()


def test_skill_conditionals_name_what_an_agent_can_observe_not_a_mode():
    for s in SKILLS:
        text = (ROOT / "skills" / s / "SKILL.md").read_text()
        for mode in ("study mode", "assistant mode", "solo mode", "the study mode"):
            assert mode not in text, (s, mode)


def test_the_prompts_are_ascii():
    for p in [ROOT / "AGENTS.md", *sorted((ROOT / "hylo" / "blocks").glob("*.md"))]:
        assert not re.search(r"[^\x00-\x7f]", p.read_text()), p


def test_every_preset_traces_its_tool_calls():
    """A note cites a result by the tool call behind it, which BuildNote finds in the session's trace: with
    tracing off, as it was through 0.13.18, only a script could be cited."""
    import yaml
    presets = sorted((ROOT / "hylo").glob("*.yaml"))
    assert len(presets) == 6
    for f in presets:
        assert yaml.safe_load(f.read_text())["toolbase"]["trace"] is True, f.name
