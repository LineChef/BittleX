"""tools/check_docs.py: broken links, volatile facts in the wrong page, anchors and orphans."""
import importlib.util
import os

_TOOLS = os.path.join(os.path.dirname(__file__), "..", "..", "tools")
_spec = importlib.util.spec_from_file_location("check_docs_under_test", os.path.join(_TOOLS, "check_docs.py"))
cd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cd)


def _tree(tmp_path, files):
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return str(tmp_path)


def _run(root):
    return cd.check(root, cd.md_files(root))


def test_clean_tree_has_no_errors(tmp_path):
    root = _tree(tmp_path, {
        "README.md": "See [caps](docs/capabilities.md) and [guide](docs/guides/g.md#setup).\n",
        "docs/capabilities.md": "# Caps\n\nWhat works.\n",
        "docs/README.md": "# Docs\n\n[g](guides/g.md)\n",
        "docs/guides/g.md": "# G\n\nSetup\n-----\n\nHello\n",
    })
    errors, warnings = _run(root)
    assert errors == [] and warnings == []


def test_broken_relative_link_is_an_error_but_urls_and_code_are_ignored(tmp_path):
    root = _tree(tmp_path, {
        "README.md": "[gone](docs/missing.md) and [web](https://example.com/x.md) and `[ex](nope.md)`\n\n```\n[fenced](also-nope.md)\n```\n",
    })
    errors, _ = _run(root)
    assert len(errors) == 1 and "docs/missing.md" in errors[0]


def test_hard_coded_test_counts_only_fail_in_pages_that_must_stay_current(tmp_path):
    root = _tree(tmp_path, {
        "README.md": "The suite has 679 tests.\n",
        "docs/guides/g.md": "all 599 passing\n",
        "docs/rl/some-log.md": "that night 659 tests passed\n",
        "docs/plan-detail/p.md": "22 new tests\n",
    })
    errors, _ = _run(root)
    flagged = sorted(e.split(":")[0] for e in errors)
    assert flagged == ["README.md", "docs/guides/g.md"]


def test_deployed_policy_name_is_allowed_only_on_status(tmp_path):
    root = _tree(tmp_path, {
        "pi_pipeline/gait/residual_policy.py": 'DEFAULT_POLICY = "Foo_Candidate9_ppo.onnx"\n',
        "docs/STATUS.md": "deployed: Foo_Candidate9\n",
        "docs/capabilities.md": "uses Foo_Candidate9 today\n",
        "docs/rl/log.md": "promoted Foo_Candidate9\n",
    })
    errors, _ = _run(root)
    assert [e.split(":")[0] for e in errors] == ["docs/capabilities.md"]


def test_missing_anchor_and_orphan_page_are_warnings_not_errors(tmp_path):
    root = _tree(tmp_path, {
        "docs/README.md": "[a](a.md#nope)\n",
        "docs/a.md": "# A\n",
        "docs/lonely.md": "# Nobody links here\n",
    })
    errors, warnings = _run(root)
    assert errors == []
    assert any("anchor #nope" in w for w in warnings) and any("orphan" in w and "lonely.md" in w for w in warnings)


def test_the_real_repo_docs_pass(tmp_path):
    """The docs in this repo are held to the same rules the pre-commit hook enforces."""
    root = os.path.abspath(os.path.join(_TOOLS, ".."))
    errors, _ = cd.check(root, cd.md_files(root))
    assert errors == [] and cd.backlog_errors(root) == []


def test_readability_warnings_for_published_pages():
    page = "# T\n\nDecided (user, 2026-10-21) to do it.\n"
    out = cd.readability_warnings("docs/guides/x.md", page)
    assert any("attribution" in w for w in out)
    assert cd.readability_warnings("docs/guides/x.md", "---\naudience: visitor\n---\n# T\n\nOne clear opening sentence.\n") == []
    assert any("no opening paragraph" in w for w in cd.readability_warnings("docs/guides/x.md", "# T\n\n- only a list\n"))


def test_a_pipe_table_is_an_error_but_a_table_in_a_code_fence_and_plain_pipes_are_not():
    assert cd.table_lines("# T\n\nintro\n\n| a | b |\n|---|---|\n| x | y |\n") == [5]
    assert cd.table_lines("# T\n\n```\n| a | b |\n|---|---|\n```\n") == []
    assert cd.table_lines("# T\n\nUse a | b | c in the shell.\n- **x**: y | z\n") == []


def test_a_section_heading_written_with_two_hashes_is_an_error_in_a_published_page():
    import md_headings as mh
    ok = "# T\n\nIntro.\n\nSection\n-------\n\nText\n"
    assert [h for h in mh.parse_headings(ok) if h[1] == 2] == [(4, 2, "Section")]
    bad = "# T\n\nIntro.\n\n## Section\n\nText\n"
    assert mh.h2_to_setext(bad)[0] == ok


def test_images_need_alt_text_a_small_size_and_a_safe_svg(tmp_path):
    (tmp_path / "docs" / "guides").mkdir(parents=True)
    (tmp_path / "docs" / "guides" / "g.md").write_text("# G\n\nIntro.\n\n![](x.png)\n\n![ok](y.png)\n")
    (tmp_path / "docs" / "images").mkdir()
    (tmp_path / "docs" / "images" / "big.png").write_bytes(b"0" * (cd.RASTER_MAX + 1))
    (tmp_path / "docs" / "images" / "bad.svg").write_text("<svg><script>x()</script></svg>")
    out = cd.image_errors(str(tmp_path), ["docs/guides/g.md"])
    assert any("no alt text" in e for e in out) and any("big.png" in e and "KB" in e for e in out) and any("bad.svg" in e and "script" in e for e in out)
