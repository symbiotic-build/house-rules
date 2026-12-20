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


class ResolutionTests(Fixture):
    def test_branch_follows_latest_commit_and_commit_stays_pinned(self):
        config, pin = self.tour()
        repo = self.repository(config)
        first = hr.resolve(repo)
        self.assertEqual([layer["source"] for layer in first["layers"]], ["fetched", "fetched", "pinned"])
        self.assertEqual(first["layers"][2]["revision"], pin)
        team_new = self.push("team-rules", {"rules/team.md": "# Team v2\n"})
        self.push("rust-settings", {"README.md": "newer\n"})
        self.expire_answers()
        second = hr.resolve(repo)
        self.assertEqual(second["layers"][1]["revision"], team_new)
        self.assertEqual(second["layers"][2]["revision"], pin)
        self.assertTrue((Path(second["layers"][1]["tree"]) / "rules/team.md").read_text().startswith("# Team v2"))

    def test_one_run_asks_each_branch_once(self):
        config, _ = self.tour()
        repo = self.repository(config)
        first = hr.resolve(repo)
        self.addCleanup(setattr, hr, "ANSWERS", None)
        for name, seed in (("memo filled by the run's first resolution", None), ("memo seeded from exec's record", first)):
            with self.subTest(name):
                hr.ANSWERS = {}
                if seed:
                    hr.remember(seed)
                first = seed or hr.resolve(repo)
                self.push("team-rules", {"rules/team.md": f"# Team after {name}\n"})
                self.expire_answers()
                later = hr.resolve(repo)
                self.assertEqual([(layer["revision"], layer["source"]) for layer in later["layers"]],
                                 [(layer["revision"], layer["source"]) for layer in first["layers"]])
        hr.ANSWERS = None
        self.assertNotEqual(hr.resolve(repo)["layers"][1]["revision"], first["layers"][1]["revision"])

    def test_two_layers_of_one_branch_share_one_answer_and_each_warning_names_its_layer(self):
        config, _ = self.tour()
        team = dict(config["sources"][1], name="team-copy")
        config["sources"].insert(2, team)  # the same URL and branch under a second name
        repo = self.repository(config)
        shim, log = self.root / "bin", self.root / "ls-remote.log"
        shim.mkdir()
        real = subprocess.run(["sh", "-c", "command -v git"], capture_output=True, text=True, check=True,
                              stdin=subprocess.DEVNULL).stdout.strip()
        (shim / "git").write_text(f'#!/bin/sh\ncase " $* " in *" ls-remote "*) echo "$*" >> {shlex.quote(str(log))};; '
                                  f'esac\nexec {shlex.quote(real)} "$@"\n')
        (shim / "git").chmod(0o755)
        # The clock moves past the reuse window as soon as the first layer's answer is published, as a slow first
        # fetch would make it; only the resolution's own sharing then saves the second layer's ask.
        published, real_time = hr.answer_path(team["url"], "branch", "main"), time.time
        clock = lambda: real_time() + (hr.REUSE_SECONDS + 1 if published.exists() else 0)
        with mock.patch.dict(os.environ, {"PATH": f"{shim}{os.pathsep}{os.environ['PATH']}"}), \
                mock.patch("time.time", side_effect=clock):
            record = hr.resolve(repo)
        asked = log.read_text().splitlines()
        self.assertEqual(sum(team["url"] in line for line in asked), 1, asked)  # team-copy took team-rules' answer
        self.assertEqual(record["layers"][2]["revision"], record["layers"][1]["revision"])
        os.rename(str(self.root / "remotes"), str(self.root / "remotes-away"))
        self.expire_answers()
        offline = hr.resolve(repo)
        named = [w for w in offline["warnings"] if " team-" in w]
        self.assertEqual([w.split("; using ")[1].split(" main ")[0] for w in named], ["team-rules", "team-copy"],
                         offline["warnings"])

    def test_passed_deadline_uses_only_cached_answers(self):
        config, _ = self.tour()
        repo = self.repository(config)
        first = hr.resolve(repo)
        self.push("team-rules", {"rules/team.md": "# Team v2\n"})
        self.expire_answers()
        status = hr.Deadline(0, "not asked (status never fetches)", "run: checks.py prepare")
        record = hr.resolve(repo, deadline=status)
        team = record["layers"][1]
        self.assertEqual((team["revision"], team["source"]), (first["layers"][1]["revision"], "offline"))
        self.assertIn(f"warning: not asked (status never fetches); using team-rules main as last answered "
                      f"{team['fetched']}, {team['revision']}", record["warnings"])
        os.environ["HOUSE_RULES_CACHE"] = str(self.root / "empty-cache")
        with self.assertRaises(hr.Failure) as caught:
            hr.resolve(repo, deadline=status)
        self.assertEqual(str(caught.exception), (
            f"house-rules: house-rules branch main, which this repository requires, cannot be downloaded from "
            f"{config['sources'][0]['url']}: not asked (status never fetches); run: checks.py prepare"))

    def test_branch_answer_is_reused_within_the_window(self):
        config, _ = self.tour()
        repo = self.repository(config)
        first = hr.resolve(repo)
        self.push("team-rules", {"rules/team.md": "# Team v2\n"})
        second = hr.resolve(repo)
        self.assertEqual(second["layers"][1]["source"], "reused")
        self.assertEqual(second["layers"][1]["revision"], first["layers"][1]["revision"])

    def test_offline_uses_the_last_fetch_with_a_warning_and_stops_without_one(self):
        config, pin = self.tour()
        repo = self.repository(config)
        fetched = hr.resolve(repo)
        os.rename(str(self.root / "remotes"), str(self.root / "remotes-away"))
        self.expire_answers()
        offline = hr.resolve(repo)
        self.assertEqual([layer["source"] for layer in offline["layers"]], ["offline", "offline", "pinned"])
        self.assertEqual(offline["layers"][1]["revision"], fetched["layers"][1]["revision"])
        self.assertTrue(any(w.startswith("warning: cannot reach file://") and "team-rules main as last answered" in w
                            for w in offline["warnings"]), offline["warnings"])
        subprocess.run(["rm", "-rf", str(self.root / "cache")], check=True, stdin=subprocess.DEVNULL)
        with self.assertRaises(hr.Failure) as caught:
            hr.resolve(repo)
        self.assertRegex(str(caught.exception), (
            r"\Ahouse-rules: house-rules branch main, which this repository requires, cannot be downloaded from "
            + re.escape(config["sources"][0]["url"]) + r": fatal: .+; run again when online\Z"))

    def test_missing_pinned_commit_and_missing_branch_name_their_layer(self):
        config, _ = self.tour()
        config["sources"][2]["ref"] = "0" * 40
        with self.assertRaises(hr.Failure) as caught:
            hr.resolve(self.repository(config))
        self.assertRegex(str(caught.exception), (
            rf"\Ahouse-rules: rust-settings commit {'0' * 40}, which this repository requires, cannot be downloaded "
            + re.escape(f"from {config['sources'][2]['url']}: the server has no commit {'0' * 40} (")
            + r".+\); check the ref in house-rules\.json\Z"))
        config["sources"][2]["ref"] = "release"
        with self.assertRaises(hr.Failure) as caught:
            hr.resolve(self.repository(config))
        self.assertIn("rust-settings branch release, which this repository requires, cannot be downloaded from file://",
                      str(caught.exception))
        self.assertTrue(str(caught.exception).endswith(": the server has no branch release; check the ref in "
                                                       "house-rules.json"), str(caught.exception))

    def test_revision_override_replaces_house_rules_for_one_run(self):
        config, _ = self.tour()
        old = run(self.root / "work" / "house-rules", "rev-parse", "HEAD")
        self.push("house-rules", {"INDEX.md": "newer\n"})
        with mock.patch.dict(os.environ, {hr.OVERRIDE: old}):
            record = hr.resolve(self.repository(config))
        self.assertEqual(record["layers"][0]["source"], "override")
        self.assertEqual(record["layers"][0]["revision"], old)
        self.assertIn(f"warning: TEST OVERRIDE HOUSE_RULES_REVISION={old}; this run does not use house-rules main",
                      record["warnings"])

    def test_link_mode_uses_the_checkout_and_warns(self):
        config, _ = self.tour()
        repo = self.repository(config)
        checkout = self.root / "work" / "team-rules"
        (checkout / "rules/team.md").write_text("# Team, edited\n")
        self.assertEqual(hr.main(["link", str(checkout), "--url", config["sources"][1]["url"]]), 0)
        record = hr.resolve(repo)
        layer = record["layers"][1]
        self.assertEqual((layer["source"], layer["tree"], layer["link"]["dirty"]), ("link", str(checkout), True))
        self.assertIn(f"warning: LINKED team-rules -> {checkout} at {layer['revision']} with uncommitted changes; "
                      "this run does not use the fetched source", record["warnings"])
        self.assertEqual(hr.main(["unlink", str(checkout)]), 0)
        self.assertEqual(hr.resolve(repo)["layers"][1]["source"], "fetched")

    def test_link_variable_and_its_refusals(self):
        config, _ = self.tour()
        repo = self.repository(config)
        checkout = str(self.root / "work" / "house-rules")
        with mock.patch.dict(os.environ, {hr.LINK: checkout}):
            self.assertEqual(hr.resolve(repo)["layers"][0]["source"], "link")
        with mock.patch.dict(os.environ, {hr.LINK: checkout, hr.OVERRIDE: "a" * 40}):
            with self.assertRaises(hr.Failure) as caught:
                hr.resolve(repo)
        self.assertEqual((str(caught.exception), caught.exception.status),
                         ("house-rules: set HOUSE_RULES_LINK or HOUSE_RULES_REVISION, not both", 1))
        hr.write_links({config["sources"][1]["url"]: str(self.root / "gone")})
        with self.assertRaises(hr.Failure) as caught:
            hr.resolve(repo)
        self.assertTrue(str(caught.exception).endswith(f"house-rules unlink with its checkout path: team-rules "
                                                       f"{config['sources'][1]['url']} -> {self.root / 'gone'}"))

    def test_no_configuration_uses_the_global_sources_and_moves_default(self):
        fork = self.source("house-rules", {"INDEX.md": "fork rules\n"})
        repo = self.repository()
        (self.root / "config" / "house-rules").mkdir(parents=True)
        hr.global_path().write_text(json.dumps({"version": 1, "sources": [{"name": "house-rules", "url": fork}]}))
        record = hr.resolve(repo)
        self.assertEqual(record["configuration"], {"origin": "global", "commit": None})
        self.assertEqual(record["layers"][0]["url"], fork)
        self.assertEqual(os.readlink(str(hr.cache_root() / "default")), record["layers"][0]["tree"])
        self.assertEqual(hr.describe(record)[0],
                         f"house-rules: repository {repo}, configuration none (global default sources)")
        hr.global_path().unlink()
        self.assertEqual(hr.default_sources([]), ([{"name": "house-rules", "url": hr.DEFAULT_URL, "ref": "main"}],
                                                  "default"))

    def test_configuration_from_a_commit(self):
        config, _ = self.tour()
        repo = self.repository(config)
        run(repo, "add", "-A")
        run(repo, "commit", "-q", "-m", "adopt")
        (Path(repo) / hr.CONFIG).write_text(json.dumps({"version": 2, "sources": [config["sources"][0]]}))
        record = hr.resolve(repo, rev="HEAD")
        self.assertEqual(len(record["layers"]), 3)
        self.assertEqual(record["configuration"]["origin"], "commit")
        self.assertEqual(len(hr.resolve(repo)["layers"]), 1)


class ConfigurationTests(Fixture):
    def refused(self, config, message):
        with self.assertRaises(hr.Failure) as caught:
            hr.repository_config(json.dumps(config))
        self.assertIn(message, str(caught.exception))

    def test_repository_configuration_refusals(self):
        source = {"name": "house-rules"}
        self.refused({"version": 2, "sources": [{"name": "team", "url": "u"}]},
                     "sources[0] must be house-rules; House Rules is always the first layer")
        self.refused({"version": 2, "sources": [source, {"name": "team", "url": "u"}, {"name": "team", "url": "v"}]},
                     "the name team is used twice")
        self.refused({"version": 2, "sources": [source, {"name": "team"}]}, "layer team needs a url")
        self.refused({"version": 2, "sources": [source, {"name": "Team", "url": "u"}]}, "lower kebab case")
        self.refused({"version": 2, "sources": [source, {"name": "house-rules", "url": "u"}]},
                     "only the first layer may be named house-rules")
        self.refused({"version": 2, "sources": [dict(source, ref="bad..ref")]}, "is not a branch name Git accepts")
        self.refused({"version": 2, "sources": [source], "checks": {"whitespace": {"enforced": False}}}, "only a layer file decides")
        self.refused({"version": 3}, "has version 3; this house-rules command knows version 2; install the newer command: "
                     "python3 <House Rules checkout>/scripts/house_rules.py install")
        self.refused({"version": 2, "pin": "x"}, "unknown field pin")
        self.refused({"version": 2}, "sources is required")
        self.refused({"version": 2, "sources": [source], "git_settings": {}}, "unknown field git_settings")
        self.refused({"version": 2, "sources": [dict(source, ref="a" * 64)]},
                     "house-rules: house-rules: SHA-256 sources are not supported yet")
        self.assertEqual(hr.repository_config(json.dumps({"version": 2, "sources": [source]}))["sources"],
                         [{"name": "house-rules", "url": hr.DEFAULT_URL, "ref": "main"}])

    def test_layers_apply_in_order_field_by_field_with_their_labels(self):
        config, _ = self.tour()
        config["checks"] = {"whitespace": {"stages": ["ci"], "reason": "Whitespace runs in CI here."}}
        repo = self.repository(config)
        record = hr.resolve(repo)
        result = hr.effective(record, hr.repository_config(json.dumps(config)), repo)
        self.assertEqual(result["checks"]["spec-docs"]["stages"], ["pre-push", "ci"])
        self.assertEqual(result["checks"]["spec-docs"]["run"], ["spec", "{snapshot}"])
        self.assertEqual(result["layers_of"]["spec-docs"]["stages"], "rust-settings/rust")
        self.assertEqual(result["layers_of"]["spec-docs"]["run"], "house-rules")
        self.assertEqual(result["budgets"]["pre-commit"]["seconds"], 20)
        self.assertEqual([(s["key"], s["layer"], s["replaces"]) for s in result["settings"]], [
            ("budgets.pre-commit", "team-rules", None),
            ("checks.spec-docs.stages", "rust-settings/rust", "house-rules"),
            ("checks.cargo-deny", "rust-settings/rust", None),
            ("checks.whitespace.stages", "repository", "house-rules")])
        self.assertEqual([label for label, _ in result["context"]], ["team-rules"])
        self.assertIn("  checks.spec-docs.stages = [\"pre-push\", \"ci\"]  from rust-settings/rust; replaces house-rules "
                      "(reason: Spec checks run at pre-push in Rust services.)", hr.describe_settings(result["settings"]))

    def test_a_change_without_a_reason_is_refused(self):
        config, _ = self.tour()
        config["checks"] = {"spec-docs": {"stages": ["ci"]}}
        repo = self.repository(config)
        with self.assertRaises(hr.Failure) as caught:
            hr.effective(hr.resolve(repo), hr.repository_config(json.dumps(config)), repo)
        self.assertEqual(str(caught.exception), "house-rules: repository checks.spec-docs.stages: sets a field "
                                                "that rust-settings/rust set; add a reason")
        config["checks"] = {"spec-docs": {"stages": ["pre-push", "ci"]}}  # the value it already has
        with self.assertRaises(hr.Failure) as caught:  # an equal value needs a reason too: one merge rule
            hr.resolve(self.repository(config))
        self.assertEqual(str(caught.exception), "house-rules: repository checks.spec-docs.stages: sets a field "
                                                "that rust-settings/rust set; add a reason")
        config["checks"] = {"spec-docs": {"stages": ["pre-push", "ci"], "reason": "Kept on purpose."}}
        self.assertEqual(hr.resolve(self.repository(config))["layers"][0]["name"], "house-rules")  # with a reason

    def test_a_layer_file_that_lists_sources_is_refused(self):
        config, _ = self.tour()
        self.push("team-rules", {hr.RULESET: {"version": 1, "sources": []}})
        repo = self.repository(config)
        with self.assertRaises(hr.Failure) as caught:
            hr.effective(hr.resolve(repo), hr.repository_config(json.dumps(config)), repo)
        self.assertEqual(str(caught.exception), "house-rules: team-rules ruleset.json: only house-rules.json lists "
                                                "sources")

    def test_an_unknown_profile_is_refused(self):
        config, _ = self.tour()
        config["profiles"] = ["rust", "haskell"]
        repo = self.repository(config)
        with self.assertRaises(hr.Failure) as caught:
            hr.effective(hr.resolve(repo), hr.repository_config(json.dumps(config)), repo)
        self.assertEqual(str(caught.exception), "house-rules: profile haskell is defined by no layer "
                                                "(house-rules, team-rules, rust-settings)")

    def test_machine_files_only_warn(self):
        config, _ = self.tour()
        repo = self.repository(config)
        record = hr.resolve(repo)
        parsed = hr.repository_config(json.dumps(config))
        home = self.root / "config" / "house-rules"
        home.mkdir(parents=True)
        hr.global_path().write_text(json.dumps({"version": 1, "budgets": {"pre-commit": {"seconds": 1}}}))
        result = hr.effective(record, parsed, repo, hooks=True)  # team-rules set this stage: a reason is needed
        self.assertEqual(result["budget_layers"]["pre-commit"], "team-rules")
        self.assertIn("warning: global budgets.pre-commit: sets a field that team-rules set; add a reason; the global "
                      "budget is ignored", result["warnings"])
        budget = {"seconds": 1, "reason": "This machine is slow."}
        hr.global_path().write_text(json.dumps({"version": 1, "budgets": {"pre-commit": budget}}))
        result = hr.effective(record, parsed, repo, hooks=True)
        self.assertEqual(result["budgets"]["pre-commit"], budget)  # a budget replaces its stage's entry whole
        self.assertEqual(result["budget_layers"]["pre-commit"], "global")
        self.assertNotEqual(hr.effective(record, parsed, repo)["budgets"]["pre-commit"], budget)  # hooks only
        hr.global_path().write_text(json.dumps({"version": 1, "checks": {}}))  # personal checks are cut
        self.assertTrue(any("unknown field checks; allowed: version, sources, budgets" in w
                            for w in hr.effective(record, parsed, repo, hooks=True)["warnings"]))
        hr.global_path().write_text("{not json")
        warnings = hr.effective(record, parsed, repo, hooks=True)["warnings"]
        self.assertTrue(any(w.startswith("warning: ") and "invalid JSON" in w and "ignoring the global configuration" in w
                            for w in warnings), warnings)


class CommandTests(Fixture):
    def test_urls_key_the_cache_as_written_and_carry_no_credentials(self):
        self.assertEqual(hr.source_folder("git@github.com:owner/rules.git").name,
                         __import__("hashlib").sha256(b"git@github.com:owner/rules.git").hexdigest())
        self.assertNotEqual(hr.source_folder("alice@host:rules.git"), hr.source_folder("bob@host:rules.git"))
        self.assertNotEqual(hr.source_folder("https://example.com/rules"), hr.source_folder("https://example.com/rules/"))
        source = {"name": "house-rules"}
        for url in ("https://token@github.com/owner/rules", "http://user:pw@host/rules", "ssh://git:pw@host/rules"):
            with self.assertRaises(hr.Failure) as caught:
                hr.repository_config(json.dumps({"version": 2, "sources": [source, {"name": "team", "url": url}]}))
            self.assertIn("the URL of team carries credentials; use a Git credential helper", str(caught.exception))
        for url in ("https::https://user:token@host/rules", "ext::ssh -i key host %S rules", "::host/rules",
                    "git+x.y-z::host/rules"):
            with self.assertRaises(hr.Failure) as caught:  # the address inside is never checked, so the form is refused
                hr.repository_config(json.dumps({"version": 2, "sources": [source, {"name": "team", "url": url}]}))
            self.assertIn("the URL of team uses Git's <transport>:: form, which this command does not accept; use a "
                          "plain URL and a Git credential helper", str(caught.exception))
        for url in ("ssh://git@host/rules", "file:///srv/a::b/rules", "[::1]:rules", "ssh://[::1]/rules",
                    "-x::host/rules"):  # Git reads none of these as a helper
            self.assertEqual(hr.repository_config(json.dumps({"version": 2, "sources": [
                source, {"name": "team", "url": url}]}))["sources"][1]["url"], url)

    def test_text_form_of_the_tour(self):
        config, pin = self.tour()
        repo = self.repository(config)
        lines = hr.describe(hr.resolve(repo))
        self.assertEqual(lines[0], f"house-rules: repository {repo}, configuration house-rules.json (working tree)")
        house = config["sources"][0]["url"]
        self.assertRegex(lines[1], rf"^house-rules: layer house-rules   {house} ref main -> [0-9a-f]{{40}} \(fetched "
                                   r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\)$")
        self.assertRegex(lines[3], rf"^house-rules: layer rust-settings {config['sources'][2]['url']} ref {pin} "
                                   r"\(pinned\)$")
        self.assertEqual(lines[4], "house-rules: profiles rust, specs")

    def test_init_writes_detected_profiles_once(self):
        repo = self.repository(files={"Cargo.toml": "", "docs/ENTITIES.json": "{}", "package.json": "{}"})
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(hr.main(["init", "--repo", repo]), 0)
        self.assertEqual(json.loads((Path(repo) / hr.CONFIG).read_text()),
                         {"version": 2, "sources": [{"name": "house-rules", "ref": "main"}], "profiles": ["rust", "specs"], "checks": {}})
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(hr.main(["init", "--repo", repo]), 1)

    def test_exec_hook_runs_the_resolved_script_with_the_record_and_input(self):
        script = "import json, os, sys\nprint(json.loads(os.environ['HOUSE_RULES_RESOLVED'])['layers'][0]['revision'])\n" \
                 "print(sys.stdin.read())\n"
        house = self.source("house-rules", {"scripts/show.py": script})
        repo = self.repository({"version": 2, "sources": [{"name": "house-rules", "url": house}]})
        revision = run(self.root / "work" / "house-rules", "rev-parse", "HEAD")
        hook_input = json.dumps({"cwd": repo, "session_id": "s"})
        proc = subprocess.run([sys.executable, "-I", str(SCRIPT), "exec", "--hook", "scripts/show.py"],
                              input=hook_input.encode(), stdin=None, capture_output=True, cwd=str(self.root), env=os.environ)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.decode().splitlines(), [revision, hook_input])

    def test_a_hook_script_missing_from_the_pinned_version_is_a_nonblocking_error(self):
        house = self.source("house-rules", {"scripts/show.py": "print('shown')\n"})
        repo = self.repository({"version": 2, "sources": [{"name": "house-rules", "url": house}]})
        for hook, status in ((["--hook"], 1), ([], 2)):  # exit 2 would block an agent's tool call
            proc = subprocess.run([sys.executable, "-I", str(SCRIPT), "exec", *hook, "--repo", repo,
                                   "scripts/checks/build_hook.py", "claude"], input=json.dumps({"cwd": repo}).encode(),
                                  stdin=None, capture_output=True, cwd=str(self.root), env=os.environ)
            self.assertEqual(proc.returncode, status, proc.stderr)
            self.assertIn(b"has no scripts/checks/build_hook.py; check the path or the house-rules ref", proc.stderr)
            self.assertEqual(proc.stdout, b"")

    def test_failed_resolution_in_a_hook_falls_back_to_the_default_tree(self):
        house = self.source("house-rules", {"scripts/show.py": "print('rules from', __file__)\n"})
        (self.root / "config" / "house-rules").mkdir(parents=True)
        hr.global_path().write_text(json.dumps({"version": 1, "sources": [{"name": "house-rules", "url": house}]}))
        tree = hr.resolve(None)["layers"][0]["tree"]
        repo = self.repository({"version": 2, "sources": [{"name": "house-rules", "url": house, "ref": "gone"}]})
        command = [sys.executable, "-I", str(SCRIPT), "exec", "--hook", "scripts/show.py"]
        proc = subprocess.run(command, input=json.dumps({"cwd": repo}).encode(), stdin=None, capture_output=True,
                              env=os.environ)
        lines = proc.stdout.decode().splitlines()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(lines[0].startswith(f"HOUSE RULES HOOK ERROR: house-rules: house-rules branch gone, which this "
                                            f"repository requires, cannot be downloaded from {house}: the server has no "
                                            "branch gone; check the ref in house-rules.json"), lines[0])
        self.assertIn("The House Rules below are the global default's, not this repository's resolved rules, "
                      "and this repository's custom layers are missing.", lines[0])
        self.assertEqual(lines[1], f"rules from {tree}/scripts/show.py")

    def test_one_run_variables_win_over_links_json(self):
        config, _ = self.tour()
        repo = self.repository(config)
        hr.write_links({config["sources"][0]["url"]: str(self.root / "work" / "house-rules")})
        old = run(self.root / "work" / "house-rules", "rev-parse", "HEAD")
        with mock.patch.dict(os.environ, {hr.OVERRIDE: old}):
            self.assertEqual(hr.resolve(repo)["layers"][0]["source"], "override")
        self.assertEqual(hr.resolve(repo)["layers"][0]["source"], "link")

    def test_hook_deadline_uses_the_last_answer_and_names_the_wait(self):
        config, _ = self.tour()
        repo = self.repository(config)
        first = hr.resolve(repo)
        shim = self.root / "bin"
        shim.mkdir()
        real = subprocess.run(["sh", "-c", "command -v git"], capture_output=True, text=True, check=True,
                              stdin=subprocess.DEVNULL).stdout.strip()
        (shim / "git").write_text(f'#!/bin/sh\ncase "$*" in *ls-remote*) sleep 5;; esac\nexec {real} "$@"\n')
        (shim / "git").chmod(0o755)  # a remote that stalls
        self.expire_answers()
        with mock.patch.dict(os.environ, {"PATH": f"{shim}{os.pathsep}{os.environ['PATH']}"}):
            record = hr.resolve(repo, deadline=hr.Deadline(0.3))
        self.assertEqual(record["layers"][1]["source"], "offline")
        self.assertEqual(record["layers"][1]["revision"], first["layers"][1]["revision"])
        self.assertTrue(any(w.startswith(f"warning: the server did not answer within {hr.HOOK_SECONDS} s; using "
                                         "team-rules main as last answered") for w in record["warnings"]), record["warnings"])

    def test_a_refused_fetch_fails_and_keeps_the_previous_answer(self):
        config, _ = self.tour()
        repo = self.repository(config)
        first = hr.resolve(repo)["layers"][1]["revision"]
        newer = self.push("team-rules", {"rules/team.md": "# Team v2\n"})
        self.expire_answers()
        shim = self.root / "bin"
        shim.mkdir()
        real = subprocess.run(["sh", "-c", "command -v git"], capture_output=True, text=True, check=True,
                              stdin=subprocess.DEVNULL).stdout.strip()
        (shim / "git").write_text(f'#!/bin/sh\ncase "$*" in *fetch*{newer}*) echo "fatal: refused" >&2; exit 128;; esac\n'
                                  f'exec {real} "$@"\n')  # the server refuses to send the commit it named
        (shim / "git").chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": f"{shim}{os.pathsep}{os.environ['PATH']}"}):
            with self.assertRaises(hr.Failure) as caught:
                hr.resolve(repo)
        self.assertEqual(str(caught.exception), (
            f"house-rules: team-rules branch main, which this repository requires, cannot be downloaded from "
            f"{config['sources'][1]['url']}: the server names {newer} for it but does not send it (fatal: refused); "
            "run again, or check the server"))
        self.assertEqual(hr.read_answer(config["sources"][1]["url"], "branch", "main")["revision"], first)

    def test_the_record_lists_custom_context_and_answer_times(self):
        config, _ = self.tour()
        record = hr.resolve(self.repository(config))
        self.assertEqual(record["context"], [{"layer": "team-rules", "path": "rules/team.md"}])
        answer = json.loads(hr.answer_path(config["sources"][1]["url"], "branch", "main").read_text())
        self.assertEqual(record["layers"][1]["fetched"], answer["fetched"])  # a branch: when the remote answered
        self.assertIsNone(record["layers"][2]["fetched"])  # a pin asks nothing
        self.assertFalse(any(p.name.endswith(".fetched") for p in (hr.cache_root() / "revisions").iterdir()))


class SessionContextTests(Fixture):
    def test_session_context_prints_the_resolution_and_custom_layer_context(self):
        here = Path(__file__).resolve().parent
        house = self.source("house-rules", {
            "INDEX.md": "# Index\n\n## Always load\n\n- [core rules](rules/core.md)\n\n## Load when needed\n",
            "rules/core.md": "# Core rules\n", "skills/operator-writing/SKILL.md": "# Operator writing\n",
            hr.RULESET: {"version": 1, "context": ["rules/core.md", "skills/operator-writing/SKILL.md"]},
            "scripts/session_context.py": (here / "session_context.py").read_text(),
            "scripts/house_rules.py": (here / "house_rules.py").read_text()})
        team = self.source("team-rules", {hr.RULESET: {"version": 1, "context": ["rules/team.md"]},
                                          "rules/team.md": "# Team rules\n\nReview every migration twice.\n"})
        repo = self.repository({"version": 2, "sources": [{"name": "house-rules", "url": house},
                                                          {"name": "team-rules", "url": team}]})
        custom = self.root / "config" / "house-rules" / "custom"
        custom.mkdir(parents=True)
        (custom / "INDEX.md").write_text("# This computer\n")
        revision = run(self.root / "work" / "house-rules", "rev-parse", "HEAD")
        command = [sys.executable, "-I", str(SCRIPT), "exec", "--hook", "scripts/session_context.py", "codex"]
        proc = subprocess.run(command, input=json.dumps({"cwd": repo}).encode(), stdin=None, capture_output=True,
                              env=os.environ)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn(f"House Rules part 1 of 1 (revision {revision[:12]},", text)
        self.assertIn(f"house-rules: repository {repo}, configuration house-rules.json (working tree)", text)
        self.assertRegex(text, rf"house-rules: layer team-rules  {team} ref main -> [0-9a-f]{{40}} \(fetched ")
        self.assertIn("# This computer", text)
        self.assertIn("===== House Rules file rules/core.md =====\n# Core rules", text)  # through the ruleset context
        self.assertIn("===== House Rules file team-rules rules/team.md =====\n# Team rules", text)
        self.assertNotIn("HOUSE RULES HOOK ERROR", text)
        self.assertRegex(text, r"house-rules: tree of team-rules: \S+/revisions/[0-9a-f]{40}\n")
        self.assertIn("house-rules: context of team-rules: rules/team.md\n", text)  # inside its layer's tree line
        self.assertIn("Part 1's resolution governs: read INDEX.md and every file its lines list, inside its layer's "
                      "tree.", text)
        first = re.search(r"text ([0-9a-f]{12})", text).group(1)
        self.push("team-rules", {"README.md": "a change outside the context files\n"})
        self.expire_answers()
        proc = subprocess.run(command, input=json.dumps({"cwd": repo}).encode(), stdin=None, capture_output=True,
                              env=os.environ)
        again = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertNotEqual(re.search(r"text ([0-9a-f]{12})", again).group(1), first)  # every layer's commit counts
        hr.global_path().write_text(json.dumps({"version": 1, "sources": [{"name": "house-rules", "url": house}]}))
        hr.resolve(None)  # the global default's tree, which a fallback runs from
        broken = self.root / "broken"
        broken.mkdir()
        run(broken, "init", "-q", "-b", "main")
        (broken / hr.CONFIG).write_text(json.dumps({"version": 2, "sources": [{"name": "house-rules", "url": house,
                                                                               "ref": "gone"}]}))
        proc = subprocess.run(command, input=json.dumps({"cwd": str(broken)}).encode(), stdin=None,
                              capture_output=True, env=os.environ)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        fallback = proc.stdout.decode()
        self.assertIn("# This computer", fallback)  # a fallback still reads this machine's index
        default = Path(os.path.realpath(str(hr.cache_root() / "default")))
        self.assertIn(f"(revision {default.name[:12]}, ", fallback)  # the cached tree's commit, not "unknown"
        linked = "A layer here has source link, so a split cannot be recovered by rereading"
        self.assertNotIn(linked, text)  # fetched and pinned trees can be reread
        self.assertEqual(hr.main(["link", str(self.root / "work" / "team-rules"), "--url", team]), 0)
        proc = subprocess.run(command, input=json.dumps({"cwd": repo}).encode(), stdin=None, capture_output=True,
                              env=os.environ)
        self.assertIn(linked, json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"])

    def test_a_fallback_part_and_its_failure_line_stay_under_the_cap(self):
        here = Path(__file__).resolve().parent
        import session_context
        banner = "\n===== House Rules file rules/big.md =====\n"
        most = 10 ** len(str(session_context.SLOTS * 100))  # a later part's room before any fallback reserve
        room = session_context.CAP - 4 - session_context.units(session_context.end_line(most, most)) - \
            session_context.units(session_context.label(most, most, "0" * 12, "0" * 12, "rules/big.md", "Big"))
        # A part holds big.md with 300 units to spare after the 601 a fallback line and its end take; small.md takes
        # more than those 300, so it shares big.md's part only when that room is not kept.
        body = "w " * ((room - 601 - 300 - session_context.units(banner) - len("# Big\n\n")) // 2)
        house = self.source("house-rules", {
            "INDEX.md": "# Index\n\n## Always load\n\n- [core rules](rules/core.md)\n",
            "rules/core.md": "# Core rules\n", "rules/big.md": "# Big\n\n" + body + "\n",
            "rules/small.md": "# Small\n\n" + "s " * 200 + "\n",
            hr.RULESET: {"version": 1, "context": ["rules/core.md", "rules/big.md", "rules/small.md"]},
            "scripts/session_context.py": (here / "session_context.py").read_text(),
            "scripts/house_rules.py": (here / "house_rules.py").read_text()})
        (self.root / "config" / "house-rules" / "custom").mkdir(parents=True)
        (self.root / "config" / "house-rules" / "custom" / "INDEX.md").write_text("# This machine\n")
        hr.global_path().write_text(json.dumps({"version": 1, "sources": [{"name": "house-rules", "url": house}]}))
        hr.resolve(None)  # the global default's tree
        missing = "file://" + str(self.root / "missing" / ("g/" * 300)) + "rules.git"  # its error repeats the URL
        repo = self.repository({"version": 2, "sources": [{"name": "house-rules", "url": house},
                                                          {"name": "team-rules", "url": missing}]})
        for part, content in (("1", "# Core rules"), ("2", "w w w"), ("3", "s s s")):
            proc = subprocess.run([sys.executable, "-I", str(SCRIPT), "exec", "--hook", "scripts/session_context.py",
                                   "claude", part], input=json.dumps({"cwd": repo}).encode(), stdin=None,
                                  capture_output=True, env=os.environ)
            out = proc.stdout.decode().rstrip("\n")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            first, rest = out.split("\n", 1)
            self.assertTrue(first.startswith("HOUSE RULES HOOK ERROR: house-rules: "), first)
            # The long URL, and the Git error that repeats it, give way in their middle; the cause's end stays.
            self.assertRegex(first, r" file://\S*…\S*g/grules\.git' does not appear to be a git repository; ")
            self.assertIn("; run again when online. ", first)  # the failure's repair stays
            self.assertTrue(first.endswith("The House Rules below are the global default's, not this repository's "
                                           "resolved rules, and this repository's custom layers are missing."), first)
            self.assertLessEqual(len(first.encode("utf-16-le")) // 2, 600)  # the line the issue bounds
            self.assertIn(f"===== House Rules part {part} of 3 ", rest)
            self.assertIn(content, rest)  # each section arrives whole, in its own part
            self.assertNotIn("is not in this context", rest)
            self.assertLess(len(out.encode("utf-16-le")) // 2, 10_000)  # the hook output Claude Code takes
            self.assertNotIn("-character cap", out)

    def test_a_fallback_line_keeps_its_cause_repair_and_explanation(self):
        here = Path(__file__).resolve().parent
        long = self.root / "/".join(["c" * 100] * 7)  # a cache path longer than the whole line
        os.environ["HOUSE_RULES_CACHE"] = str(long)
        house = self.source("house-rules", {
            "INDEX.md": "# Index\n", "rules/core.md": "# Core rules\n", hr.RULESET: {"version": 1, "context": ["rules/core.md"]},
            "scripts/session_context.py": (here / "session_context.py").read_text(),
            "scripts/house_rules.py": (here / "house_rules.py").read_text()})
        (self.root / "config" / "house-rules").mkdir(parents=True)
        hr.global_path().write_text(json.dumps({"version": 1, "sources": [{"name": "house-rules", "url": house}]}))
        hr.resolve(None)  # the global default's tree
        team = self.source("team-rules", {hr.RULESET: {"version": 1}})
        explanation = (". The House Rules below are the global default's, not this repository's resolved rules, and "
                       "this repository's custom layers are missing.")
        def linked(name, url):
            return {"version": 2, "sources": [{"name": "house-rules", "url": house}, {"name": name, "url": url}]}
        broken = ["HOUSE RULES HOOK ERROR: house-rules: a linked checkout is not the root of a Git working tree; "
                  "house-rules cache list shows the link, then run house-rules unlink with its checkout path: "]
        g7 = "/" + "/".join(["g" * 100] * 7)
        cases = [  # each configuration, the link it finds, and what its line keeps
            ({"version": 2, "sources": [{"name": "house-rules", "url": house}], "\udc80": 1}, None,
             ["house-rules: ", "house-rules.json: unknown field \\udc80; allowed: "]),
            ({"version": 2, "sources": [{"name": "house-rules", "url": house}, {"name": "team-rules", "url": house,
                                                                               "ref": "gone-" + "b" * 700}]}, None,
             ["team-rules branch gone-bbb", "; check the ref in house-rules.json"]),
            # links to missing checkouts: a 3 030-character path, a path with spaces, one just longer than the line,
            (linked("team-rules", team), "/" + "/".join(["g" * 100] * 30), broken),
            (linked("team-rules", team), "/" + "/".join(["g g " * 25] * 8), broken),
            (linked("team-rules", team), g7, broken),
            # a 700-character URL, a URL with a space, and a 700-character layer name
            (linked("team-rules", "file:///tmp/" + "k" * 700 + "/missing"), g7, broken),
            (linked("team-rules", "file:///tmp/team rules.git"), "/tmp/gone", broken),
            (linked("t" * 700, team), g7, broken)]
        for config, link, kept in cases:
            if link:
                hr.write_links({config["sources"][1]["url"]: link})
            repo = self.repository(config)
            proc = subprocess.run([sys.executable, "-I", str(SCRIPT), "exec", "--hook", "scripts/session_context.py",
                                   "claude", "1"], input=json.dumps({"cwd": repo}).encode(), stdin=None,
                                  capture_output=True, env=os.environ)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            first, rest = proc.stdout.decode().split("\n", 1)
            self.assertLessEqual(len(first.encode("utf-16-le")) // 2, 600, first)
            self.assertTrue(first.startswith("HOUSE RULES HOOK ERROR: house-rules: "), first)
            self.assertTrue(first.endswith(explanation), first)
            for text in kept:
                self.assertIn(text, first)
            self.assertIn("# Core rules", rest)  # the default's rules still follow
            if link:  # the printed repair works: cache list shows the link, and unlink removes it by its path
                listed = subprocess.run([sys.executable, "-I", str(SCRIPT), "cache", "list"], capture_output=True,
                                        stdin=subprocess.DEVNULL, env=os.environ).stdout.decode()
                self.assertIn(f"{config['sources'][1]['url']}\n  linked to {link}\n", listed)
                repair = subprocess.run([sys.executable, "-I", str(SCRIPT), "unlink", link], capture_output=True,
                                        stdin=subprocess.DEVNULL, env=os.environ)
                self.assertEqual(repair.returncode, 0, repair.stderr)
                self.assertEqual(hr.read_links(), {})
        healthy = str((self.root / "work" / "team-rules").resolve())  # a broken link whose URL is a healthy link's path
        hr.write_links({healthy: "/tmp/gone", house: healthy})
        repair = subprocess.run([sys.executable, "-I", str(SCRIPT), "unlink", "/tmp/gone"], capture_output=True,
                                stdin=subprocess.DEVNULL, env=os.environ)
        self.assertEqual(repair.returncode, 0, repair.stderr)
        self.assertEqual(hr.read_links(), {house: healthy})  # the repair removes only the broken link

    def test_large_resolutions_name_their_files(self):
        here = Path(__file__).resolve().parent
        names = [f"rules/r{n:03}-{'x' * 40}.md" for n in range(60)]  # 60 resolution lines still fit in part 1
        house = self.source("house-rules", {
            "INDEX.md": "# Index\n\n## Always load\n\n- [core rules](rules/core.md)\n\n## Load when needed\n",
            "rules/core.md": "# Core rules\n", hr.RULESET: {"version": 1, "context": ["rules/core.md"]},
            "scripts/session_context.py": (here / "session_context.py").read_text(),
            "scripts/house_rules.py": (here / "house_rules.py").read_text()})
        long = "rules/" + "/".join(["n" * 60] * 11) + ".md"  # a 680-character path its banner and label repeat
        import session_context
        room = session_context.capacity(2, long, "Long")  # a later part's room, which the section's body alone fits
        team = self.source("team-rules", {hr.RULESET: {"version": 1, "context": [*names, "rules/big.md", long]},
                                          "rules/big.md": "# Big\n\n" + "word " * 3000 + "\n",
                                          long: "# Long\n\n" + "w " * ((room - 30) // 2) + "\n",
                                          **{name: "# r\n" for name in names}})
        repo = self.repository({"version": 2, "sources": [{"name": "house-rules", "url": house},
                                                          {"name": "team-rules", "url": team}]})
        record = hr.resolve(repo)
        tree = Path(hr.layer_tree(record, "team-rules"))
        import importlib.util
        spec = importlib.util.spec_from_file_location("context", hr.layer_tree(record) / "scripts/session_context.py")
        context = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(context)  # the script as the resolved tree holds it
        with mock.patch.dict(os.environ, {hr.RESOLVED: json.dumps(record)}):
            rev, packed, too_long = context.parts(context.root(), [])
            outputs = [context.render(n, rev, packed) for n in range(1, len(packed) + 1)]  # none over the cap
        whole = "".join(outputs)
        self.assertIn("\n===== House Rules resolution =====\n", outputs[0])  # part 1 starts with the resolution
        self.assertLess(whole.index("House Rules resolution ====="), whole.index("House Rules file INDEX.md"))
        self.assertTrue(all(f"context of team-rules: {name}\n" in outputs[0] for name in names))  # all in part 1
        text = "".join(outputs)
        self.assertIn(f"Read it from {tree / 'rules/big.md'}.", text)  # the real file, not a path under House Rules
        self.assertIn(f"Read it from {tree / long}.", text)  # fits alone, but not with its banner: the error instead
        self.assertEqual(text.count(long), 2)  # in full only in its resolution line and the error; labels shorten it

    def test_an_oversized_resolution_delivers_the_default_it_names(self):
        here = Path(__file__).resolve().parent
        names = [f"rules/r{n:03}-{'x' * 40}.md" for n in range(200)]  # resolution lines too large for part 1
        house = self.source("house-rules", {
            "INDEX.md": "# Index A\n\n## Always load\n\n- [core rules](rules/core.md)\n",
            "rules/core.md": "# Core rules\n", hr.RULESET: {"version": 1, "context": ["rules/core.md"]},
            "scripts/session_context.py": (here / "session_context.py").read_text(),
            "scripts/house_rules.py": (here / "house_rules.py").read_text()})
        team = self.source("team-rules", {hr.RULESET: {"version": 1, "context": names}, **{n: "# r\n" for n in names}})
        record = hr.resolve(self.repository({"version": 2, "sources": [{"name": "house-rules", "url": house},
                                                                      {"name": "team-rules", "url": team}]}))
        first = Path(hr.layer_tree(record))
        second = self.root / "second"
        shutil.copytree(str(first), str(second))
        link = hr.cache_root() / "default"
        if link.is_symlink():
            link.unlink()
        link.symlink_to(second)
        import importlib.util
        spec = importlib.util.spec_from_file_location("context", first / "scripts/session_context.py")
        context = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(context)
        with mock.patch.dict(os.environ, {hr.RESOLVED: json.dumps(record)}):
            context.oversized()  # the run decides on its default here, before the changes below
            link.unlink()
            link.symlink_to(first)  # the default moves while the run builds its part
            (second / "INDEX.md").unlink()  # and an editor removes the decided tree's index
            text = context.claude(1)
        self.assertIn(f"the global default's ({second.resolve()})", text)  # the tree the run decided on
        self.assertIn(str(second.resolve()), text.split("\n", 1)[1])  # is the tree it gives
        self.assertNotIn("# Index A", text)  # never the repository's own tree under that name

    def test_kimi_records_a_session_only_after_complete_rules(self):
        here = Path(__file__).resolve().parent
        house = self.source("house-rules", {
            "INDEX.md": "# Index\n\n## Always load\n\n- [core rules](rules/core.md)\n\n## Load when needed\n",
            "rules/core.md": "# Core rules\n", hr.RULESET: {"version": 1, "context": ["rules/core.md"]},
            "scripts/session_context.py": (here / "session_context.py").read_text(),
            "scripts/house_rules.py": (here / "house_rules.py").read_text()})
        team = self.source("team-rules", {hr.RULESET: {"version": 1, "context": ["rules/bad.md"]},
                                          "rules/bad.md": b"# Bad \xff\n"})  # not UTF-8
        repo = self.repository({"version": 2, "sources": [{"name": "house-rules", "url": house},
                                                          {"name": "team-rules", "url": team}]})
        custom = self.root / "config" / "house-rules" / "custom"
        custom.mkdir(parents=True)
        (custom / "INDEX.md").write_text("# This computer\n")
        kimi = self.root / "kimi"
        command = [sys.executable, "-I", str(SCRIPT), "exec", "--hook", "scripts/session_context.py", "kimi", "prompt"]

        def prompt():
            proc = subprocess.run(command, input=json.dumps({"cwd": repo, "session_id": "s1"}).encode(), stdin=None,
                                  capture_output=True, env=dict(os.environ, KIMI_CODE_HOME=str(kimi)))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return proc.stdout.decode()
        self.assertIn("HOUSE RULES HOOK ERROR: cannot read ", prompt())
        self.assertFalse((kimi / "house-rules-sessions" / "s1").exists())  # incomplete rules record nothing
        self.push("team-rules", {"rules/bad.md": "# Bad, repaired\n"})
        self.expire_answers()
        self.assertIn("# Bad, repaired", prompt())  # the next prompt delivers the repaired file
        self.assertTrue((kimi / "house-rules-sessions" / "s1").exists())
        self.assertEqual(prompt(), "")  # a session that has the complete rules gets nothing more
        hr.global_path().write_text(json.dumps({"version": 1, "sources": [{"name": "house-rules", "url": house}]}))
        hr.resolve(None)  # the global default's tree, which a failed resolution falls back to
        (Path(repo) / hr.CONFIG).write_text(json.dumps({"version": 2, "sources": [
            {"name": "house-rules", "url": house, "ref": "gone"}]}))
        proc = subprocess.run(command, input=json.dumps({"cwd": repo, "session_id": "s2"}).encode(), stdin=None,
                              capture_output=True, env=dict(os.environ, KIMI_CODE_HOME=str(kimi)))
        self.assertIn("HOUSE RULES HOOK ERROR: house-rules: house-rules branch gone, which this repository requires",
                      proc.stdout.decode())
        self.assertFalse((kimi / "house-rules-sessions" / "s2").exists())  # the default's rules are not complete
        tree = hr.layer_tree(hr.resolve(None))
        direct = subprocess.run([sys.executable, "-I", str(tree / "scripts/session_context.py"), "kimi", "prompt"],
                                input=json.dumps({"session_id": "s3"}).encode(), stdin=None, capture_output=True,
                                env={k: v for k, v in dict(os.environ, KIMI_CODE_HOME=str(kimi)).items()
                                     if k not in (hr.DEADLINE, hr.RESOLVED)})
        self.assertIn("# Core rules", direct.stdout.decode())
        self.assertTrue((kimi / "house-rules-sessions" / "s3").exists())  # a direct hook in revisions/ completes
        checkout = self.root / "work" / "house-rules"
        self.assertEqual(hr.main(["link", str(checkout), "--url", house]), 0)
        hr.resolve(None)  # the global default now points to the linked checkout
        (Path(repo) / hr.CONFIG).write_text(json.dumps({"version": 2, "sources": [
            {"name": "house-rules", "url": house}, {"name": "team-rules", "url": team, "ref": "gone"}]}))
        proc = subprocess.run(command, input=json.dumps({"cwd": repo, "session_id": "s4"}).encode(), stdin=None,
                              capture_output=True, env=dict(os.environ, KIMI_CODE_HOME=str(kimi)))
        self.assertIn("HOUSE RULES HOOK ERROR: house-rules: team-rules branch gone, which this repository requires",
                      proc.stdout.decode())
        self.assertIn(f"Read the files from {checkout.resolve()} directly.", proc.stdout.decode())  # the linked default
        self.assertFalse((kimi / "house-rules-sessions" / "s4").exists())  # a linked default's fallback is not complete

    def test_an_older_default_names_its_repair_and_keeps_the_machine_index(self):
        here = Path(__file__).resolve().parent
        names = [f"rules/r{n:03}-{'x' * 40}.md" for n in range(200)]
        loader = "print('older loader ran')\n"
        older = self.source("older", {"INDEX.md": "# Index\n\n## Always load\n\n- [core](rules/core.md)\n",
                                      "rules/core.md": "# Older core\n", "scripts/session_context.py": loader})
        (self.root / "config" / "house-rules" / "custom").mkdir(parents=True)
        (self.root / "config" / "house-rules" / "custom" / "INDEX.md").write_text("# This machine\n")
        hr.global_path().write_text(json.dumps({"version": 1, "sources": [{"name": "house-rules", "url": older}]}))
        tree = Path(hr.layer_tree(hr.resolve(None)))  # the default, from before ruleset.json
        house = self.source("house-rules", {
            "INDEX.md": "# Index\n", "rules/core.md": "# Core rules\n",
            hr.RULESET: {"version": 1, "context": ["rules/core.md"]},
            "scripts/session_context.py": (here / "session_context.py").read_text(),
            "scripts/house_rules.py": (here / "house_rules.py").read_text()})
        team = self.source("team-rules", {hr.RULESET: {"version": 1, "context": names}, **{n: "# r\n" for n in names}})
        repo = self.repository({"version": 2, "sources": [{"name": "house-rules", "url": house},
                                                          {"name": "team-rules", "url": team}]})
        command = [sys.executable, "-I", str(SCRIPT), "exec", "--hook", "scripts/session_context.py", "codex"]
        proc = subprocess.run(command, input=json.dumps({"cwd": repo}).encode(), stdin=None, capture_output=True,
                              env=os.environ)
        text = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("HOUSE RULES HOOK ERROR: the resolution lines need ", text)
        self.assertIn(f"HOUSE RULES HOOK ERROR: {tree.resolve() / hr.RULESET} is missing, so this tree's always-load "
                      "rules are not in this context", text)
        self.assertIn("scripts/house_rules.py install", text)
        self.assertIn("# This machine", text)  # the configuration folder's index, chosen by the current script
        self.assertNotIn("older loader ran", text)  # the default's own script never runs
        self.assertNotIn("# Older core", text)

    def test_a_resolution_too_large_for_part_1_gives_the_default_rules(self):
        here = Path(__file__).resolve().parent
        names = [f"rules/r{n:03}-{'x' * 40}.md" for n in range(200)]  # about 17 000 characters of resolution lines
        house = self.source("house-rules", {
            "INDEX.md": "# Index\n\n## Always load\n\n- [core rules](rules/core.md)\n\n## Load when needed\n",
            "rules/core.md": "# Core rules\n", hr.RULESET: {"version": 1, "context": ["rules/core.md"]},
            "scripts/session_context.py": (here / "session_context.py").read_text(),
            "scripts/house_rules.py": (here / "house_rules.py").read_text()})
        team = self.source("team-rules", {hr.RULESET: {"version": 1, "context": names}, **{n: "# r\n" for n in names}})
        layer = "team-" + "rules-" * 18 + "x"  # 114 characters: the message shortens it after counting its files
        (self.root / "config" / "house-rules").mkdir(parents=True)
        hr.global_path().write_text(json.dumps({"version": 1, "sources": [{"name": "house-rules", "url": house}]}))
        hr.resolve(None)  # the global default's tree
        (self.root / "config" / "house-rules" / "custom").mkdir()
        (self.root / "config" / "house-rules" / "custom" / "INDEX.md").write_text("# This machine\n")
        self.push("house-rules", {"rules/later.md": "# Later\n"})  # the repository resolves a newer commit
        self.expire_answers()
        repo = self.repository({"version": 2, "sources": [{"name": "house-rules", "url": house},
                                                          {"name": layer, "url": team}]})
        command = [sys.executable, "-I", str(SCRIPT), "exec", "--hook", "scripts/session_context.py", "codex"]
        proc = subprocess.run(command, input=json.dumps({"cwd": repo}).encode(), stdin=None, capture_output=True,
                              env=os.environ)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        default = Path(os.path.realpath(str(hr.cache_root() / "default")))
        self.assertNotEqual(default.name, run(self.root / "work" / "house-rules", "rev-parse", "HEAD"))
        self.assertRegex(text, r"HOUSE RULES HOOK ERROR: the resolution lines need \d+ characters, more than the 8800 "
                               rf"part 1 holds; {layer[:99]}… lists the most context files \(200\)\. The House Rules "
                               rf"below are the global default's \({re.escape(str(default))}\)")
        self.assertNotIn("context of team-", text)  # no part of the oversized resolution is given
        self.assertNotIn("rules/r000-", text)
        self.assertIn("===== House Rules file rules/core.md =====", text)  # the default's own rules
        self.assertIn(f"Read the files from {default} directly.", text)
        self.assertIn("# This machine", text)  # the configuration folder's machine index
        kimi = self.root / "kimi"
        command[-1:] = ["kimi", "prompt"]
        proc = subprocess.run(command, input=json.dumps({"cwd": repo, "session_id": "s1"}).encode(), stdin=None,
                              capture_output=True, env=dict(os.environ, KIMI_CODE_HOME=str(kimi)))
        self.assertIn("the resolution lines need", proc.stdout.decode())
        self.assertFalse((kimi / "house-rules-sessions" / "s1").exists())  # the default's rules are not complete



if __name__ == "__main__":
    unittest.main()
