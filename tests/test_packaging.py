"""Layout and version consistency across hosts."""
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugins/safe-migration'
SKILL = PLUGIN / 'skills/safe-migration'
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
    for manifest in ('plugins/safe-migration/.claude-plugin/plugin.json', 'plugins/safe-migration/.codex-plugin/plugin.json'):
        assert load(manifest)['version'] == version, manifest
    assert f'## [{version}]' in (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8')


def test_manifests_point_at_the_one_skill():
    assert load('plugins/safe-migration/.codex-plugin/plugin.json')['skills'] == './skills/'
    for manifest in ('.claude-plugin/marketplace.json', '.agents/plugins/marketplace.json'):
        assert [p['name'] for p in load(manifest)['plugins']] == [SKILL.name], manifest
    assert load('.claude-plugin/marketplace.json')['plugins'][0]['source'] == './plugins/safe-migration'
    assert load('.agents/plugins/marketplace.json')['plugins'][0]['source']['path'] == './plugins/safe-migration'
    assert not (PLUGIN / 'SKILL.md').exists()
    assert not (PLUGIN / 'commands').exists()


def test_plugin_holds_only_files_the_directory_accepts():
    # The Claude plugin directory refuses scripts and repo files from unverified publishers.
    files = [p for p in PLUGIN.rglob('*') if p.is_file() and p.name != '.DS_Store'
             and p.relative_to(PLUGIN).parts[0] != 'evals']
    for path in files:
        assert path.suffix in {'.md', '.json', '.png'} or path.name == 'LICENSE', path
        assert path.name.lower() not in {'agents.md', 'claude.md', 'claude.local.md'}, path
        assert not path.read_bytes().startswith(b'#!'), path
    assert (PLUGIN / 'LICENSE').read_bytes() == (ROOT / 'LICENSE').read_bytes()


def test_plugin_text_avoids_what_the_directory_flags():
    # The directory matches words in every file, so harmless mentions are refused too.
    flagged = re.compile(
        r'```(?:bash|sh|shell|zsh|console)\b|~/|\.claude\b|\.mcp\.json|\.env\b|\b(?:CLAUDE|AGENTS)\.md'
        r'|\$\{?[A-Za-z_]|&#?\w+;|!`|--allowed-?tools|SessionStart|(?:Pre|Post)ToolUse'
        r'|\b(?:npm|npx|pnpm|yarn|pip|pipx|uvx|brew|curl|wget|sudo|chmod|docker|pwd|install(?:ed|s)?)\b', re.I)
    for path in PLUGIN.rglob('*'):
        if path.suffix in {'.md', '.json'} and path.relative_to(PLUGIN).parts[0] != 'evals':
            found = flagged.findall(path.read_text(encoding='utf-8'))
            assert not found, (path, found)


def test_skill_links_stay_inside_the_skill_folder():
    links = re.findall(r'\]\(([^)#]+)\)', TEXT)
    assert links
    for link in links:
        target = (SKILL / link).resolve()
        assert target.is_file() and SKILL in target.parents, link


@pytest.mark.skipif(not (PLUGIN / 'evals').is_dir(), reason='evals/ is local only')
def test_eval_cases_are_complete():
    cases = [p.parent for p in (PLUGIN / 'evals').glob('*/case.yaml')]
    assert cases
    for case in cases:
        assert f'name: {case.name}\n' in (case / 'case.yaml').read_text(encoding='utf-8'), case.name
        assert (case / 'prompt.md').is_file(), case.name
        assert (case / 'place-files.sh').is_file(), case.name
        assert any((case / 'files').iterdir()), case.name
        assert any((case / 'graders').glob('*.md')), case.name
