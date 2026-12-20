from pathlib import Path

SKILLS_DIR = Path("skills")


def list_available_skills() -> list[dict[str, str]]:
    """L1 Progressive Disclosure: only return skill names and short descriptions."""
    items = []
    if not SKILLS_DIR.exists():
        return items
    for skill_md in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        name = skill_md.parent.name
        desc = ""
        for line in skill_md.read_text(encoding="utf-8").splitlines():
            if line.startswith("description:"):
                desc = line.split(":", 1)[1].strip()
                break
        items.append({"name": name, "description": desc})
    return items


def load_skill(skill_name: str) -> str:
    """L2 Progressive Disclosure: load full SKILL.md instructions on demand."""
    target = (SKILLS_DIR / skill_name / "SKILL.md").resolve()
    if SKILLS_DIR.resolve() not in target.parents or not target.exists():
        return f"Skill '{skill_name}' not found."
    return target.read_text(encoding="utf-8")