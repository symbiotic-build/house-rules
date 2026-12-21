from house_rules_test_support import (
    contextlib,
    io,
    json,
    os,
    re,
    shlex,
    shutil,
    subprocess,
    sys,
    tempfile,
    threading,
    time,
    unittest,
    Path,
    mock,
    hr,
    SCRIPT,
    GIT_ENV,
    run,
    Fixture,
)


class RoundOneTests(Fixture):
    """Defects Warden's round 1 on the resolver found, one test each."""

    def test_resolve_refuses_an_unknown_profile_on_the_command_line(self):
        config, _ = self.tour()
        config["profiles"] = ["rust", "haskell"]
        code, _, err = self.command("resolve", "--repo", self.repository(config))
        self.assertEqual((code, err.strip().splitlines()[-1]),
                         (2, "house-rules: profile haskell is defined by no layer (house-rules, team-rules, rust-settings)"))

    def test_invalid_check_entries_are_refused(self):
        config, _ = self.tour()
        for checks, message in (({"lint": {}}, "check lint has no run"),
                                ({"lint": {"run": ["x"], "stages": ["merge"], "paths": ["**"], "fix": "f",
                                           "reason": "r"}}, "stages has the wrong type or value"),
                                ({"whitespace": {"colour": "red", "reason": "r"}}, "unknown check field colour")):
            config["checks"] = checks
            with self.assertRaises(hr.Failure) as caught:
                hr.resolve(self.repository(config))
            self.assertIn(message, str(caught.exception))

    def test_a_sha1_source_is_fetched_whatever_the_personal_default_format(self):
        config, pin = self.tour()
        home = self.root / "home-config"
        home.write_text("[init]\n\tdefaultObjectFormat = sha256\n")
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(home)}):
            layer = hr.resolve(self.repository(config))["layers"][2]
        self.assertEqual(layer["revision"], pin)

    def test_a_branch_name_with_a_unicode_line_separator_resolves(self):
        config, _ = self.tour()
        branch = "team rules"
        work = self.root / "work" / "team-rules"
        run(work, "push", "-q", "origin", f"main:refs/heads/{branch}")
        config["sources"][1]["ref"] = branch
        record = hr.resolve(self.repository(config))
        self.assertEqual(record["layers"][1]["revision"], run(work, "rev-parse", "HEAD"))

    def test_branch_records_for_slashed_names_are_one_file_each(self):
        config, _ = self.tour()
        work = self.root / "work" / "team-rules"
        for branch in ("a", "a.json/b", "feature/x"):
            run(work, "push", "-q", "origin", f"main:refs/heads/{branch}")
            config["sources"][1]["ref"] = branch
            hr.resolve(self.repository(config))
        folder = hr.source_folder(config["sources"][1]["url"]) / "branches"
        self.assertEqual(sorted(p.name for p in folder.iterdir() if not p.name.startswith(".")),
                         sorted(f"{hr.digest(b)}.json" for b in ("a", "a.json/b", "feature/x")))
        self.assertEqual(sorted(name for _, _, name, *_ in hr.answers(folder.parent)), ["a", "a.json/b", "feature/x"])

    def test_another_spelling_of_a_url_is_another_source(self):
        config, _ = self.tour()
        repo = self.repository(config)
        hr.resolve(repo)
        os.rename(str(self.root / "remotes"), str(self.root / "remotes-away"))
        self.expire_answers()
        config["sources"][1]["url"] += "/"  # the same repository, spelled with a trailing slash: no shared answer
        with self.assertRaises(hr.Failure) as caught:
            hr.resolve(self.repository(config))
        self.assertIn(f"team-rules branch main, which this repository requires, cannot be downloaded from "
                      f"{config['sources'][1]['url']}: fatal: ", str(caught.exception))

    def test_house_rules_profiles_need_reasons_too(self):
        config, _ = self.tour()
        ruleset = json.loads((self.root / "work" / "house-rules" / hr.RULESET).read_text())
        ruleset["profiles"]["rust"] = {"checks": {"spec-docs": {"stages": ["ci"]}}}
        self.push("house-rules", {hr.RULESET: ruleset})
        with self.assertRaises(hr.Failure) as caught:
            hr.resolve(self.repository(config))
        self.assertEqual(str(caught.exception), "house-rules: house-rules/rust checks.spec-docs.stages: sets a "
                                                "field that house-rules set; add a reason")

    def test_an_explicit_repository_wins_over_inherited_git_bindings(self):
        config, _ = self.tour()
        chosen = self.repository(config)
        other = self.root / "other"
        other.mkdir()
        run(other, "init", "-q", "-b", "main")
        with mock.patch.dict(os.environ, {"GIT_DIR": str(other / ".git"), "GIT_WORK_TREE": str(other)}):
            self.assertEqual(hr.find_repository(chosen), chosen)
            self.assertEqual(len(hr.resolve(chosen)["layers"]), 3)

    def test_expected_errors_are_messages_not_tracebacks(self):
        code, _, err = self.command("resolve", "--repo", str(self.root / "nowhere"))
        self.assertEqual((code, "Traceback" in err), (1, False))
        (self.root / "config" / "house-rules").mkdir(parents=True)
        hr.links_path().write_text('{"version": 1, "links": [{"key": 1}]}')
        code, _, err = self.command("cache", "list")
        self.assertEqual((code, "Traceback" in err), (2, False))
        self.assertIn("is not a links file", err)
        code, _, err = self.command("exec", "--hook", "scripts/x.py", stdin=json.dumps({"cwd": "/no/such"}).encode())
        self.assertEqual((code, "Traceback" in err), (0, False))

    def test_link_refuses_a_bare_repository(self):
        bare = self.root / "remotes" / "bare.git"
        bare.parent.mkdir(parents=True, exist_ok=True)
        run(self.root, "init", "-q", "--bare", str(bare))
        code, _, err = self.command("link", str(bare), "--url", "https://example.com/team/rules")
        self.assertEqual(code, 1)
        self.assertIn("is not the root of a Git working tree", err)

    def test_exec_prints_resolution_warnings(self):
        house = self.source("house-rules", {"scripts/show.py": "print('ran')\n"})
        repo = self.repository({"version": 2, "sources": [{"name": "house-rules", "url": house}]})
        checkout = self.root / "work" / "house-rules"
        code, out, err = self.command("exec", "--repo", repo, "scripts/show.py", env={hr.LINK: str(checkout)})
        self.assertEqual((code, out), (0, "ran\n"))
        self.assertIn(f"warning: LINKED house-rules -> {checkout}", err)

    def test_context_and_exec_paths_stay_inside_their_trees(self):
        outside = self.root / "outside.md"
        outside.write_text("# not the layer's\n")
        config, _ = self.tour()
        work = self.root / "work" / "team-rules"
        os.symlink(str(outside), str(work / "rules" / "escape.md"))
        self.push("team-rules", {hr.RULESET: {"version": 1, "context": ["rules/escape.md"]}})
        with self.assertRaises(hr.Failure) as caught:
            hr.resolve(self.repository(config))
        self.assertIn("context file rules/escape.md is not a file inside the layer", str(caught.exception))
        house = self.source("house-rules-2", {"scripts/show.py": "print('ran')\n"})
        repo = self.repository({"version": 2, "sources": [{"name": "house-rules", "url": house}]})
        for path in (str(self.root / "outside.md"), "../outside.md"):
            code, _, err = self.command("exec", "--repo", repo, path)
            self.assertEqual(code, 1, err)

    def test_init_refuses_profiles_resolution_would_reject(self):
        repo = self.repository()
        for profiles in (["Rust"], ["rust", "rust"]):
            code, _, _ = self.command("init", "--repo", repo, *[a for p in profiles for a in ("--profile", p)])
            self.assertEqual(code, 2)
            self.assertFalse((Path(repo) / hr.CONFIG).exists())

    def test_usage_errors_exit_1(self):
        self.assertEqual(self.command("no-such-command")[0], 1)
        self.assertEqual(self.command("exec")[0], 1)

    def test_a_linked_layer_keeps_its_configured_ref_kind(self):
        config, pin = self.tour()
        hr.write_links({config["sources"][2]["url"]: str(self.root / "work" / "rust-settings")})
        layer = hr.resolve(self.repository(config))["layers"][2]
        self.assertEqual((layer["source"], layer["ref_kind"]), ("link", "commit"))
        self.assertIn(f"ref {pin} link ", hr.describe_layer(layer, 13))

    def test_hook_fallback_passes_no_inherited_resolution(self):
        script = "import os\nprint(os.environ.get('HOUSE_RULES_RESOLVED', 'none'))\n"
        house = self.source("house-rules", {"scripts/show.py": script})
        (self.root / "config" / "house-rules").mkdir(parents=True)
        hr.global_path().write_text(json.dumps({"version": 1, "sources": [{"name": "house-rules", "url": house}]}))
        hr.resolve(None)
        repo = self.repository({"version": 2, "sources": [{"name": "house-rules", "url": house, "ref": "gone"}]})
        code, out, _ = self.command("exec", "--hook", "scripts/show.py", stdin=json.dumps({"cwd": repo}).encode(),
                                    env={hr.RESOLVED: '{"version": 1, "layers": []}'})
        self.assertEqual(out.splitlines()[-1], "none")

    def test_a_linked_global_default_moves_default_and_an_obstruction_fails(self):
        house = self.source("house-rules", {"INDEX.md": "rules\n"})
        (self.root / "config" / "house-rules").mkdir(parents=True)
        hr.global_path().write_text(json.dumps({"version": 1, "sources": [{"name": "house-rules", "url": house}]}))
        hr.resolve(None)
        checkout = str(self.root / "work" / "house-rules")
        hr.write_links({house: checkout})
        hr.resolve(None)
        self.assertEqual(os.readlink(str(hr.cache_root() / "default")), checkout)
        (hr.cache_root() / "default").unlink()
        (hr.cache_root() / "default").mkdir()
        with self.assertRaises(hr.Failure) as caught:
            hr.resolve(None)
        self.assertIn("is not a symbolic link; move it away", str(caught.exception))

    def test_a_failed_cleanup_of_a_fetch_repository_is_reported(self):
        config, pin = self.tour()
        with mock.patch.object(hr.shutil, "rmtree", side_effect=OSError(13, "Permission denied")):
            with self.assertRaises(hr.Failure) as caught:
                hr.resolve(self.repository(config))
        self.assertIn("cannot remove the temporary fetch folder", str(caught.exception))
        subprocess.run(["rm", "-rf", str(self.root / "cache")], check=True, stdin=subprocess.DEVNULL)
        shim = self.root / "bin"
        shim.mkdir()
        real = subprocess.run(["sh", "-c", "command -v git"], capture_output=True, text=True, check=True,
                              stdin=subprocess.DEVNULL).stdout.strip()
        (shim / "git").write_text(f'#!/bin/sh\ncase "$*" in *" fetch "*) echo "fatal: refused" >&2; exit 128;; esac\n'
                                  f'exec {real} "$@"\n')  # every fetch fails
        (shim / "git").chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": f"{shim}{os.pathsep}{os.environ['PATH']}"}), \
                mock.patch.object(hr.shutil, "rmtree", side_effect=OSError(13, "Permission denied")):
            with self.assertRaises(hr.Failure) as caught:
                hr.resolve(self.repository(config))
        self.assertIn("; the fetch had failed first: fatal: refused", str(caught.exception))  # the first cause stays


class RoundTwoTests(Fixture):
    """The design's round 2, the lead's decisions on it and the operator's answers, one test each."""

    def tag(self, name, ref, annotated=True):
        work = self.root / "work" / name
        run(work, *(["tag", "-a", "-m", ref, ref] if annotated else ["tag", ref]))
        run(work, "push", "-q", "origin", f"refs/tags/{ref}")

    def test_a_release_tag_is_asked_like_a_branch_and_followed_when_it_moves(self):
        config, _ = self.tour()
        work = self.root / "work" / "team-rules"
        released = run(work, "rev-parse", "HEAD")
        self.tag("team-rules", "v1.4.0")
        config["sources"][1]["ref"] = "v1.4.0"
        repo = self.repository(config)
        first = hr.resolve(repo)["layers"][1]
        self.assertEqual((first["ref_kind"], first["source"], first["revision"]), ("tag", "fetched", released))
        self.push("team-rules", {"rules/team.md": "# Team v2\n"})
        run(work, "tag", "-f", "-a", "-m", "moved", "v1.4.0")
        run(work, "push", "-q", "-f", "origin", "refs/tags/v1.4.0")
        self.assertEqual(hr.resolve(repo)["layers"][1]["revision"], released)  # reused within the 60 s window
        self.expire_answers()
        moved = run(work, "rev-parse", "HEAD")
        again = hr.resolve(repo)["layers"][1]
        self.assertEqual((again["source"], again["revision"]), ("fetched", moved))  # followed, as CI would
        self.assertRegex(hr.describe_layer(again, 10), rf"ref v1.4.0 -> {moved} \(fetched ")
        config["sources"][1]["ref"] = "v9.9.9"
        with self.assertRaises(hr.Failure) as caught:
            hr.resolve(self.repository(config))
        self.assertIn("team-rules release tag v9.9.9, which this repository requires, cannot be downloaded from file://",
                      str(caught.exception))
        self.assertTrue(str(caught.exception).endswith(": the server has no release tag v9.9.9; check the ref in "
                                                       "house-rules.json"), str(caught.exception))
        self.assertEqual(hr.ref_kind("v1"), "branch")  # a range is not a release tag

    def test_a_lightweight_tag_and_an_offline_tag_without_a_record(self):
        config, _ = self.tour()
        self.tag("team-rules", "v2.0.0", annotated=False)
        config["sources"][1]["ref"] = "v2.0.0"
        layer = hr.resolve(self.repository(config))["layers"][1]
        self.assertEqual(layer["revision"], run(self.root / "work" / "team-rules", "rev-parse", "HEAD"))
        os.rename(str(self.root / "remotes"), str(self.root / "remotes-away"))
        self.expire_answers()
        self.assertEqual(hr.resolve(self.repository(config))["layers"][1]["source"], "offline")  # its last answer
        config["sources"][1]["ref"] = "v2.0.1"
        with self.assertRaises(hr.Failure) as caught:
            hr.resolve(self.repository(config))
        self.assertIn("team-rules release tag v2.0.1, which this repository requires, cannot be downloaded from ",
                      str(caught.exception))
        self.assertTrue(str(caught.exception).endswith("; run again when online"), str(caught.exception))

    def test_hooks_read_the_staged_and_the_named_commit_configuration(self):
        script = "import json, os, sys\nr = json.loads(os.environ['HOUSE_RULES_RESOLVED'])\n" \
                 "print(r['configuration']['origin'], len(r['layers']))\nprint(sys.stdin.read(), end='')\n"
        config, _ = self.tour()
        self.push("house-rules", {"scripts/show.py": script})
        repo = self.repository(config)
        run(repo, "add", hr.CONFIG)
        run(repo, "commit", "-q", "-m", "adopt")
        pushed = run(repo, "rev-parse", "HEAD")
        (Path(repo) / hr.CONFIG).write_text("{not json")  # an unstaged edit never decides a hook
        code, out, err = self.command("exec", "--origin", "index", "scripts/show.py", cwd=repo)
        self.assertEqual((code, out), (0, "index 3\n"), err)
        lines = f"refs/heads/main {pushed} refs/heads/main {'0' * 40}\n"  # the pre-push hook's input
        code, out, err = self.command("exec", "--rev", "HEAD", "scripts/show.py", cwd=repo, stdin=lines.encode())
        self.assertEqual((code, out), (0, f"commit 3\n{lines}"), err)  # passed on to the runner unchanged

    def test_a_field_set_again_needs_a_reason_even_with_the_same_text(self):
        config, _ = self.tour()
        run_layer = ["{python}", "{layer}/scripts/lint.py", "{snapshot}"]
        lint = {"run": run_layer, "stages": ["ci"], "paths": ["**"], "fix": "fix it"}
        self.push("team-rules", {hr.RULESET: {"version": 1, "checks": {"lint": lint}}})
        self.push("rust-settings", {hr.RULESET: {"version": 1, "checks": {"lint": {"run": run_layer}}}})
        config["sources"][2]["ref"] = run(self.root / "work" / "rust-settings", "rev-parse", "HEAD")
        with self.assertRaises(hr.Failure) as caught:  # the same text set again needs a reason, as every field does
            hr.resolve(self.repository(config))
        self.assertEqual(str(caught.exception), "house-rules: rust-settings checks.lint.run: sets a field that team-rules "
                                                "set; add a reason")

    def test_a_hook_passes_its_deadline_to_the_script(self):
        house = self.source("house-rules", {"scripts/show.py": "import os\nprint(os.environ['HOUSE_RULES_DEADLINE'])\n"})
        repo = self.repository({"version": 2, "sources": [{"name": "house-rules", "url": house}]})
        started = time.time()
        code, out, err = self.command("exec", "--hook", "scripts/show.py", stdin=json.dumps({"cwd": repo}).encode())
        self.assertEqual(code, 0, err)
        self.assertLessEqual(abs(float(out) - (started + hr.HOOK_SECONDS)), 2)

    def test_a_cache_that_cannot_be_written_names_the_repair(self):
        config, _ = self.tour()
        cache = hr.cache_root()
        cache.mkdir(parents=True)
        cache.chmod(0o500)
        self.addCleanup(cache.chmod, 0o700)
        with self.assertRaises(hr.Failure) as caught:
            hr.resolve(self.repository(config))
        self.assertIn(f"house-rules: cannot write the cache {cache} (", str(caught.exception))
        self.assertIn("; free space, make it writable or set HOUSE_RULES_CACHE", str(caught.exception))
        self.assertEqual(list(cache.iterdir()), [])

    def test_cache_list_names_sources_records_and_links(self):
        config, _ = self.tour()
        record = hr.resolve(self.repository(config))
        checkout = str(self.root / "work" / "team-rules")
        hr.write_links({config["sources"][1]["url"]: checkout})
        code, out, _ = self.command("cache", "list")
        self.assertEqual(code, 0)
        self.assertRegex(out, rf"{re.escape(config['sources'][1]['url'])}\n  branch main -> [0-9a-f]{{40}} \(fetched "
                              rf"[^)]*\)\n  linked to {re.escape(checkout)}\n")  # the link sits under its source
        self.assertNotIn(config["sources"][2]["url"], out)  # a pin writes no record, so nothing names its source
        self.assertNotIn("\nsource ", "\n" + out)  # nor is its folder listed by its hash
        pinned = record["layers"][2]["revision"]
        self.assertRegex(out, rf"\ntree {pinned} [0-9.]+ MiB\n")  # its tree is listed

    def test_cache_list_sizes_come_from_every_file_once(self):
        tree = hr.cache_root() / "revisions" / ("a" * 40)
        tree.mkdir(parents=True)
        (tree / "big").write_bytes(b"x" * 2 * 1_048_576)
        other = hr.cache_root() / "sources" / ("b" * 64) / ".partial-x"
        other.mkdir(parents=True)
        (other / "big").write_bytes(b"x" * 1_048_576)
        code, out, err = self.command("cache", "list")
        self.assertEqual(code, 0, err)
        self.assertIn(f"tree {'a' * 40} 2.0 MiB\n", out)
        self.assertTrue(out.endswith(f"cache {hr.cache_root()} 3.0 MiB in total\n"), out)  # the tree is counted once
        records = hr.cache_root() / "sources" / ("b" * 64) / "branches"
        records.mkdir()
        (records / "x.json").write_text(json.dumps({"url": ["u"], "branch": "main", "revision": "c" * 40,
                                                    "fetched": "2026-10-24T00:00:00Z"}))
        code, _, err = self.command("cache", "list")
        self.assertEqual(code, 0)
        self.assertIn(f"warning: {records / 'x.json'} is not a usable branch record; it is left out", err)
        other.chmod(0)
        self.addCleanup(other.chmod, 0o700)
        code, out, err = self.command("cache", "list")
        self.assertEqual(code, 2)  # an unreadable folder is an error, never a smaller total
        self.assertIn("Permission denied", err)



class RoundThreeTests(Fixture):
    """The design's round 3, the lead's simplifications and the ruleset format, one test each."""

    def test_house_rules_ruleset_starts_with_the_index_always_load_list(self):
        repo = Path(__file__).resolve().parents[1]
        index = (repo / "INDEX.md").read_text().split("## Always load", 1)[1].split("\n## ", 1)[0]
        listed = __import__("re").findall(r"\]\((rules/[^)]+\.md)\)", index)
        context = hr.ruleset((repo / hr.RULESET).read_bytes(), hr.RULESET)["top"]["context"]
        self.assertTrue(listed, "INDEX.md lists no always-load rules")
        self.assertEqual(context[:len(listed)], listed)
        self.assertTrue(all((repo / path).is_file() for path in context), context)

    def test_ruleset_pack_profiles_validate_and_reject_unknown_tiers(self):
        repo = Path(__file__).resolve().parents[1]
        parsed = hr.ruleset((repo / hr.RULESET).read_bytes(), hr.RULESET)
        self.assertIn("security_audit", parsed["pack_profiles"])
        with self.assertRaisesRegex(hr.Failure, "allowed tiers"):
            hr.ruleset(json.dumps({
                "version": 1,
                "pack_profiles": {"audit": {"tier_modules": {"giant": ["rules/core.md"]}}},
            }).encode(), hr.RULESET)

    def test_profiles_apply_after_the_top_level_and_budgets_replace_per_stage(self):
        config, _ = self.tour()
        self.push("team-rules", {hr.RULESET: {"version": 1, "context": ["rules/team.md"],
                                              "budgets": {"pre-commit": {"seconds": 20, "reason": "Slow lint."}},
                                              "profiles": {"rust": {"context": ["rules/rust.md"], "budgets": {
                                                  "pre-commit": {"seconds": 30, "reason": "Rust lint."}}}}},
                                 "rules/rust.md": "# Rust\n"})
        repo = self.repository(config)
        record = hr.resolve(repo)
        self.assertEqual([(item["layer"], item["path"]) for item in record["context"]],
                         [("team-rules", "rules/team.md"), ("team-rules/rust", "rules/rust.md")])
        result = hr.effective(record, hr.repository_config(json.dumps(config)), repo)
        self.assertEqual(result["budgets"]["pre-commit"], {"seconds": 30, "reason": "Rust lint."})
        self.push("team-rules", {hr.RULESET: {"version": 1, "profiles": {"rust": {"budgets": {
            "pre-commit": {"seconds": 30}}}}, "budgets": {"pre-commit": {"seconds": 20, "reason": "Slow lint."}}}})
        self.expire_answers()
        with self.assertRaises(hr.Failure) as caught:
            hr.resolve(repo)
        self.assertEqual(str(caught.exception), "house-rules: team-rules/rust budgets.pre-commit: sets a field that "
                                                "team-rules set; add a reason")

    def test_a_tree_is_published_whole_and_never_replaced(self):
        config, pin = self.tour()
        real = os.rename
        seen = []

        def rename(source, target):
            if Path(target).parent == hr.cache_root() / "revisions":
                seen.append((Path(source) / hr.RULESET).is_file())
            return real(source, target)
        with mock.patch.object(hr.os, "rename", side_effect=rename):
            record = hr.resolve(self.repository(config))
        self.assertTrue(seen and all(seen), seen)  # every tree is complete before its rename publishes it
        tree = Path(record["layers"][2]["tree"])
        subprocess.run(["rm", "-rf", str(tree)], check=True, stdin=subprocess.DEVNULL)  # a cleared tree
        self.assertIsNone(hr.fetch_commit(config["sources"][2]["url"], pin))  # the next fetch completes it
        (tree / "marker").write_text("the existing tree\n")
        self.assertIsNone(hr.fetch_commit(config["sources"][2]["url"], pin))
        self.assertTrue((tree / "marker").is_file())  # an existing tree is never replaced

    def test_a_record_over_64_kib_is_refused_naming_the_layer(self):
        config, _ = self.tour()
        names = [f"rules/{'x' * 60}-{n}.md" for n in range(1200)]
        self.push("team-rules", {hr.RULESET: {"version": 1, "context": names}, **{name: "# r\n" for name in names}})
        with self.assertRaises(hr.Failure) as caught:
            hr.resolve(self.repository(config))
        self.assertRegex(str(caught.exception), r"^house-rules: the record for this run is \d+ bytes, over the 64 KiB "
                                                r"limit; team-rules lists the most context files \(1200\)$")



class ResolverRoundThreeTests(Fixture):
    """The resolver PR's Warden round 3, one test each."""

    def test_refused_urls_are_not_printed(self):
        source = {"name": "house-rules"}
        for url in ("https://user:SECRET@host:port/rules", "https://user:SECRET@host/rules"):
            with self.assertRaises(hr.Failure) as caught:
                hr.repository_config(json.dumps({"version": 2, "sources": [source, {"name": "team", "url": url}]}))
            self.assertNotIn("SECRET", str(caught.exception))
            self.assertIn("sources[1]: the URL of team ", str(caught.exception))
        checkout = self.root / "work" / "team-rules"
        self.source("team-rules", {"a": "b"})
        code, _, err = self.command("link", str(checkout), "--url", "https://user:SECRET@host/rules")
        self.assertEqual(code, 1)
        self.assertNotIn("SECRET", err)
        self.assertIn("the --url value carries credentials", err)
        code, _, err = self.command("link", str(checkout), "--url", "https::https://user:SECRET@host/rules")
        self.assertEqual(code, 1)  # the address inside the transport form is never saved or printed
        self.assertNotIn("SECRET", err)
        self.assertIn("the --url value uses Git's <transport>:: form", err)
        for url, message in (("", "the --url value is empty"),
                             ("https://host:port/rules", "the --url value is not a URL Git can use")):
            code, _, err = self.command("link", str(checkout), "--url", url)
            self.assertEqual(code, 1, err)  # every link refusal exits 1
            self.assertIn(message, err)
        run(checkout, "remote", "set-url", "origin", os.fsdecode(b"https://host/\xff/rules"))  # not UTF-8
        code, _, err = self.command("link", str(checkout))
        self.assertEqual(code, 1, err)
        self.assertIn(f"remote.origin.url of {checkout} is not valid text", err)
        self.assertFalse(hr.links_path().exists())
        with self.assertRaises(hr.Failure) as caught:  # a lone surrogate cannot become a cache key
            hr.check_sources([{"name": "house-rules"}, {"name": "team", "url": "https://host/\ud800"}], hr.CONFIG)
        self.assertIn("sources[1]: the URL of team is not valid text", str(caught.exception))
        with self.assertRaises(hr.Failure) as caught:  # in a repository file, the whole file is refused first
            hr.repository_config('{"version": 2, "sources": [{"name": "house-rules"}, '
                                 '{"name": "team", "url": "https://host/\\ud800"}]}')
        self.assertEqual(str(caught.exception), "house-rules: house-rules.json: the file holds text that cannot be "
                                                "printed or passed to a program")

    def test_the_staged_configuration_is_read_by_its_exact_path(self):
        repo = self.repository({"version": 2, "sources": [{"name": "house-rules"}]})
        run(repo, "add", hr.CONFIG)
        run(repo, "commit", "-q", "-m", "adopt")
        self.assertEqual(json.loads(hr.staged_configuration(repo)[0])["version"], 2)
        run(repo, "rm", "-q", "--cached", hr.CONFIG)
        self.assertIsNone(hr.staged_configuration(repo)[0])  # a staged deletion: no configuration
        Path(repo, hr.CONFIG).unlink()
        Path(repo, hr.CONFIG).mkdir()
        Path(repo, hr.CONFIG, "nested.json").write_text("{}")
        run(repo, "add", hr.CONFIG)
        with self.assertRaises(hr.Failure) as caught:  # a folder of that name is not the configuration
            hr.staged_configuration(repo)
        self.assertIn(f"cannot read {hr.CONFIG} from the index in {repo} (", str(caught.exception))

    def test_a_configuration_git_cannot_read_is_a_failure(self):
        repo = self.repository({"version": 2, "sources": [{"name": "house-rules"}]})
        run(repo, "add", hr.CONFIG)
        run(repo, "commit", "-q", "-m", "adopt")
        blob = run(repo, "rev-parse", f"HEAD:{hr.CONFIG}")
        Path(repo, ".git", "objects", blob[:2], blob[2:]).unlink()
        with self.assertRaises(hr.Failure) as caught:
            hr.read_configuration(repo, "HEAD")
        self.assertIn(f"cannot read {hr.CONFIG} from commit ", str(caught.exception))
        Path(repo, ".git", "index").write_bytes(b"not an index")
        with self.assertRaises(hr.Failure) as caught:
            hr.staged_configuration(repo)
        self.assertIn(f"cannot read {hr.CONFIG} from the index", str(caught.exception))

    def test_malformed_values_are_configuration_errors(self):
        source = {"name": "house-rules"}
        with self.assertRaises(hr.Failure) as caught:
            hr.repository_config(json.dumps({"version": 2, "sources": [dict(source, ref="ma\0in")]}))
        self.assertIn("ref must be a branch name", str(caught.exception))
        with self.assertRaises(hr.Failure) as caught:  # a lone surrogate cannot become a process argument
            hr.check_sources([{"name": "house-rules", "ref": "ma\ud800in"}], hr.CONFIG)
        self.assertIn("ref must be a branch name", str(caught.exception))
        if hasattr(sys, "set_int_max_str_digits"):  # Python 3.11 and later limit integer digits
            with self.assertRaises(hr.Failure) as caught:
                hr.load_json(b'{"version": ' + b"1" * 5000 + b"}", "f")
            self.assertIn("f: invalid JSON: ", str(caught.exception))
        self.assertEqual(hr.check_budgets({"pre-push": {"seconds": 10 ** 400}}, "f")["pre-push"]["seconds"], 10 ** 400)
        with self.assertRaises(hr.Failure):
            hr.check_budgets({"pre-push": {"seconds": float("inf")}}, "f")
        with self.assertRaises(hr.Failure) as caught:  # CI has no budget
            hr.check_budgets({"ci": {"seconds": 10}}, "f")
        self.assertIn("budgets.ci: the stages with a budget are pre-commit, pre-push", str(caught.exception))

    def test_reasons_are_text(self):
        config, _ = self.tour()
        config["checks"] = {"whitespace": {"enabled": False, "reason": "  "}}
        with self.assertRaises(hr.Failure) as caught:
            hr.resolve(self.repository(config))
        self.assertIn("reason has the wrong type or value", str(caught.exception))

    def test_a_failed_fetch_keeps_its_deadline_and_leaves_no_extraction(self):
        config, pin = self.tour()
        url = config["sources"][2]["url"]
        real_run = subprocess.run
        def run_tar_fails(*args, **kwargs):
            if args[0][0] == "tar":
                Path(args[0][4], "partial-file").write_text("x")  # extraction wrote part of the tree
                raise subprocess.TimeoutExpired("tar", 1)
            return real_run(*args, **kwargs)
        with mock.patch.object(hr.subprocess, "run", run_tar_fails):
            with self.assertRaises(hr.DeadlinePassed):
                hr.fetch_commit(url, pin)
        folder = hr.source_folder(url)
        self.assertEqual([p.name for p in folder.iterdir() if p.name.startswith(".partial-")], [])
        with mock.patch.object(hr.subprocess, "run", run_tar_fails), \
                mock.patch.object(hr.shutil, "rmtree", side_effect=OSError(13, "Permission denied")):
            with self.assertRaises(hr.Failure) as caught:
                hr.fetch_commit(url, pin)
        self.assertIn("; the fetch had failed first: the deadline passed", str(caught.exception))
        real_rmtree = shutil.rmtree
        def rmtree(path, *args, **kwargs):  # only the extraction cannot be removed
            if Path(path, "partial-file").exists():
                raise OSError(13, "Permission denied")
            return real_rmtree(path, *args, **kwargs)
        for leftover in [p for p in folder.iterdir() if p.name.startswith(".partial-")]:
            real_rmtree(leftover)
        with mock.patch.object(hr.subprocess, "run", run_tar_fails), mock.patch.object(hr.shutil, "rmtree", rmtree):
            with self.assertRaises(hr.Failure):
                hr.fetch_commit(url, pin)
        left = [p for p in folder.iterdir() if p.name.startswith(".partial-")]
        self.assertEqual([Path(p, "partial-file").exists() for p in left], [True])  # the repository went anyway

    def test_init_never_overwrites_a_file_created_after_its_check(self):
        repo = self.repository()
        path = Path(repo) / hr.CONFIG
        real = Path.exists
        def exists(self_path, *args, **kwargs):
            if self_path == path:
                path.write_text("theirs\n")  # another writer creates it right after init looked
                return False
            return real(self_path, *args, **kwargs)
        with mock.patch.object(hr.Path, "exists", exists), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(hr.main(["init", "--repo", repo]), 1)
        self.assertEqual(path.read_text(), "theirs\n")
        self.assertIn("exists; edit it instead", err.getvalue())



class ResolverRoundEightTests(Fixture):
    """The resolver PR's Warden round 8, one test each."""

    def test_a_branch_with_an_undecodable_byte_resolves(self):
        config, _ = self.tour()
        branch = os.fsdecode(b"team-\xff")  # JSON holds the byte as the escape "\udcff"
        work = self.root / "work" / "team-rules"
        with open(str(self.root / "remotes" / "team-rules.git" / "packed-refs"), "ab") as refs:
            refs.write(run(work, "rev-parse", "HEAD").encode() + b" refs/heads/team-\xff\n")  # macOS refuses the name as a file
        config["sources"][1]["ref"] = branch
        record = hr.resolve(self.repository(config))
        self.assertEqual(record["layers"][1]["revision"], run(work, "rev-parse", "HEAD"))
        self.assertTrue(hr.answer_path(config["sources"][1]["url"], "branch", branch).is_file())

    def test_a_hook_deadline_starts_before_its_input(self):
        out = self.root / "deadline"
        house = self.source("house-rules", {"scripts/show.py": "import os, sys\nopen(sys.argv[1], 'w').write("
                                                                 "os.environ['HOUSE_RULES_DEADLINE'])\n"})
        repo = self.repository({"version": 2, "sources": [{"name": "house-rules", "url": house}]})
        hr.resolve(repo)  # the tree is cached, so the hook does no fetch of its own
        started = []

        class SlowInput:
            """The agent product writes the hook's input late: the read starts, then waits."""
            def read(self):
                started.append(time.time())
                time.sleep(1.5)
                return json.dumps({"cwd": repo}).encode()
        with mock.patch.object(hr.sys, "stdin", mock.Mock(buffer=SlowInput())):
            self.assertEqual(hr.main(["exec", "--hook", "scripts/show.py", str(out)]), 0)
        self.assertLessEqual(float(out.read_text()) - started[0], hr.HOOK_SECONDS + 0.2)  # counted before the read

    def test_an_empty_tree_is_never_replaced(self):
        work = self.root / "work" / "empty"
        work.mkdir(parents=True)
        run(work, "init", "-q", "-b", "main")
        run(work, "commit", "-q", "--allow-empty", "-m", "empty")
        commit = run(work, "rev-parse", "HEAD")
        bare = self.root / "remotes" / "empty.git"
        run(self.root, "clone", "-q", "--bare", str(work), str(bare))
        run(bare, "config", "uploadpack.allowAnySHA1InWant", "true")
        url = f"file://{bare}"
        gate, shims = self.root / "gate", self.root / "shims"
        gate.mkdir()
        shims.mkdir()
        tar = shutil.which("tar")
        (shims / "tar").write_text(  # each fetch extracts, then waits at the gate until the test lets it publish
            f"#!/bin/sh\n{tar} \"$@\" || exit $?\n"
            f"if mkdir {gate}/arrived-1 2>/dev/null; then n=1; else mkdir {gate}/arrived-2; n=2; fi\n"
            f"i=0; while [ ! -e {gate}/go-$n ] && [ $i -lt 200 ]; do sleep 0.05; i=$((i+1)); done\n"
            f"[ -e {gate}/go-$n ] || exit 1\n")  # an expired gate fails the fetch, never lets it publish
        (shims / "tar").chmod(0o755)
        tree = hr.tree_folder(url, commit)
        results = []
        with mock.patch.dict(os.environ, {"PATH": f"{shims}{os.pathsep}{os.environ['PATH']}"}):
            fetches = [threading.Thread(target=lambda: results.append(hr.fetch_commit(url, commit))) for _ in range(2)]
            for fetch in fetches:
                fetch.start()
            self.wait_for(lambda: (gate / "arrived-2").is_dir())  # both checked that no tree is there yet
            (gate / "go-1").touch()
            self.wait_for(tree.is_dir)
            first = os.stat(str(tree)).st_ino
            (gate / "go-2").touch()
            for fetch in fetches:
                fetch.join(10)
        self.assertEqual(results, [None, None])
        self.assertEqual(os.stat(str(tree)).st_ino, first)  # a consumer inside the first tree keeps its folder
        self.assertEqual(list(tree.iterdir()), [])
        self.assertEqual([p for p in hr.source_folder(url).iterdir() if p.name.startswith(".partial-")], [])

    def wait_for(self, condition, seconds=10):
        ends = time.time() + seconds
        while not condition():
            self.assertLess(time.time(), ends, "the fixture's fetches did not reach the gate")
            time.sleep(0.02)

    def test_personal_git_attributes_never_drop_a_layer_file(self):
        config, _ = self.tour()
        attributes = self.root / "attributes"
        attributes.write_text("ruleset.json export-ignore\n")
        home = self.root / "gitconfig"
        home.write_text(f"[core]\n\tattributesFile = {attributes}\n")
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(home)}):
            record = hr.resolve(self.repository(config))
        self.assertTrue((Path(record["layers"][1]["tree"]) / hr.RULESET).is_file())
        self.assertIn("team-rules", {item["layer"].split("/")[0] for item in record["context"]})

    def test_text_resolve_prints_warnings_on_standard_error(self):
        config, _ = self.tour()
        repo = self.repository(config)
        checkout = self.root / "work" / "team-rules"
        self.assertEqual(hr.main(["link", str(checkout), "--url", config["sources"][1]["url"]]), 0)
        code, out, err = self.command("resolve", cwd=repo)
        self.assertEqual(code, 0, err)
        self.assertIn("warning: LINKED team-rules", err)
        self.assertNotIn("warning:", out)
        self.assertTrue(out.startswith(f"house-rules: repository {repo}, configuration house-rules.json"), out)


class GitMaintenanceTests(Fixture):
    """Issue #228 and the resolver's fetch cleanup: no detached maintenance races a removal."""

    def test_a_fetch_starts_no_background_maintenance(self):
        url = self.source("rules", {"rules/a.md": "# A\n"})
        commit = run(self.root / "work" / "rules", "rev-parse", "HEAD")
        trace = self.root / "git-trace"
        inherited = {"GIT_TRACE": str(trace), "GIT_CONFIG_PARAMETERS": "'maintenance.auto'='true'",
                     "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "true"}
        with mock.patch.dict(os.environ, inherited):  # a caller's settings, as a hook would pass them, change nothing
            self.assertIsNone(hr.fetch_commit(url, commit))
        self.assertIn("git fetch", trace.read_text())
        self.assertNotIn("maintenance run", trace.read_text())  # Git would start one, detached, after each fetch
        self.assertEqual([p for p in hr.source_folder(url).iterdir() if p.name.startswith(".partial-")], [])



if __name__ == "__main__":
    unittest.main()
