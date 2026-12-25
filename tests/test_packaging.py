"""Layout and version consistency across hosts."""
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skills/safe-migration'
TEXT = (SKILL / 'SKILL.md').read_text(encoding='utf-8')
FRONTMATTER = TEXT.split('---\n')[1]


def load(relative):
    return json.loads((ROOT / relative).read_text(encoding='utf-8'))


def test_frontmatter_uses_only_agent_skills_keys():
    # claude.ai uploads reject any other top-level key.
    keys = {line.split(':')[0] for line in FRONTMATTER.splitlines() if line and not line.startswith(' ')}
    assert {'name', 'description'} <= keys
    assert keys <= {'name', 'description', 'license', 'allowed-tools', 'metadata', 'compatibility'}


def test_name_and_description_fit_the_spec():
    assert re.search(r'^name: (.+)$', FRONTMATTER, re.M).group(1) == SKILL.name
    assert len(re.search(r'^description: (.+)$', FRONTMATTER, re.M).group(1)) <= 1024


def test_versions_match():
    version = re.search(r'^  version: "([^"]+)"', FRONTMATTER, re.M).group(1)
    for manifest in ('.claude-plugin/plugin.json', '.codex-plugin/plugin.json'):
        assert load(manifest)['version'] == version, manifest
    assert f'## [{version}]' in (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8')


def test_manifests_point_at_the_one_skill():
    assert load('.codex-plugin/plugin.json')['skills'] == './skills/'
    for manifest in ('.claude-plugin/marketplace.json', '.agents/plugins/marketplace.json'):
        assert [p['name'] for p in load(manifest)['plugins']] == [SKILL.name], manifest
    assert not (ROOT / 'SKILL.md').exists()
    assert not (ROOT / 'commands').exists()


def test_skill_links_stay_inside_the_skill_folder():
    links = re.findall(r'\]\(([^)#]+)\)', TEXT)
    assert links
    for link in links:
        target = (SKILL / link).resolve()
        assert target.is_file() and SKILL in target.parents, link


@pytest.mark.skipif(not (ROOT / 'evals').is_dir(), reason='evals/ is local only')
def test_eval_cases_are_complete():
    cases = [p.parent for p in (ROOT / 'evals').glob('*/case.yaml')]
    assert cases
    for case in cases:
        assert f'name: {case.name}\n' in (case / 'case.yaml').read_text(encoding='utf-8'), case.name
        assert (case / 'prompt.md').is_file(), case.name
        assert (case / 'place-files.sh').is_file(), case.name
        assert any((case / 'files').iterdir()), case.name
        assert any((case / 'graders').glob('*.md')), case.name
