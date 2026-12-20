from spec_docs_test_support import (
    copy,
    redirect_stdout,
    redirect_stderr,
    replace,
    io,
    json,
    random,
    re,
    string,
    Path,
    subprocess,
    tempfile,
    time,
    unittest,
    patch,
    s,
    FIXTURES,
    ACCEPTANCE,
    SETTINGS,
    miniature,
    corpus,
    edit,
    metadata,
    refresh,
    CorpusFixture,
    scan_every_pattern,
    case_equivalents,
    bare_corpus,
)

class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.started = time.monotonic()
        self.git('init', '-q')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        for path, data in miniature().items():
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture: initial corpus')

    def tearDown(self):
        self.temp.cleanup()
        print(f'fixture {self.id()}: completed in {time.monotonic() - self.started:.3f}s')

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.root), *args], stdin=subprocess.DEVNULL, capture_output=True, check=True).stdout

    def test_link_replacement_rejects_concurrent_source_edits_and_symlinks(self):
        target = self.root / ACCEPTANCE
        target.write_text(target.read_text().replace('[writer](#writer)', 'writer'))
        c = s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))
        outputs = s.link_missing(c)
        target.write_text(target.read_text() + '\nAn authored edit.\n')
        with self.assertRaisesRegex(s.SpecDocsError, 'authored destination differs'):
            s.write_outputs(c, outputs, repair=True)
        self.assertIn('An authored edit.', target.read_text())
        target.unlink()
        target.symlink_to(self.root / SETTINGS)
        with self.assertRaisesRegex(s.SpecDocsError, 'symlink destination'):
            s.write_outputs(c, outputs, repair=True)

    def test_link_pruning_command_uses_replacement_safety_and_is_idempotent(self):
        target = self.root / ACCEPTANCE
        target.write_text(target.read_text() + '\n[writer](#writer), [writer](#writer).\n')
        c = s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))
        outputs = s.link_missing(c, prune_repeats=True)
        target.write_text(target.read_text() + '\nAn authored edit.\n')
        with self.assertRaisesRegex(s.SpecDocsError, 'authored destination differs'):
            s.write_outputs(c, outputs, repair=True)
        original = target.read_text()
        target.unlink()
        target.symlink_to(self.root / SETTINGS)
        with self.assertRaisesRegex(s.SpecDocsError, 'symlink destination'):
            s.write_outputs(c, outputs, repair=True)
        target.unlink()
        target.write_text(original)
        args = ['link', '--prune-repeats', '--root', str(self.root), '--fixture', '--json']
        for expected in ([ACCEPTANCE], []):
            with patch('builtins.print') as output:
                self.assertEqual(s.main(args), 0)
                self.assertEqual(json.loads(output.call_args[0][0])['linked'], expected)
        self.assertIn('writer, writer.', target.read_text())
        for command in ('check', 'generate', 'context'):
            with patch('builtins.print'):
                self.assertEqual(s.main([command, '--prune-repeats', '--root', str(self.root)]), 2)

    def test_link_command_writes_repairs_reports_remaining_errors_and_is_idempotent(self):
        target = self.root / ACCEPTANCE
        target.write_text(target.read_text().replace('[writer](#writer)', 'writer'))
        args = ['link', '--root', str(self.root), '--fixture', '--json']
        with patch('builtins.print') as output:
            self.assertEqual(s.main(args), 0)
            self.assertEqual(json.loads(output.call_args[0][0])['linked'], [ACCEPTANCE])
        self.assertIn('[writer](#writer)', target.read_text())
        with patch('builtins.print') as output:
            self.assertEqual(s.main(args), 0)
            self.assertEqual(json.loads(output.call_args[0][0])['linked'], [])
        target.write_text(target.read_text().replace('[writer](#writer)', 'writer') + '\n`writer`\n')
        with patch('builtins.print') as output:
            self.assertEqual(s.main(args), 1)
            result = json.loads(output.call_args[0][0])
            self.assertEqual(result['linked'], [ACCEPTANCE])
            self.assertTrue(any(d['code'] == 'D12' for d in result['errors']))
        for option in ('--staged', '--rev', '--base', '--assignment'):
            with patch('builtins.print'):
                extra = [option] if option == '--staged' else [option, 'HEAD']
                # --assignment is refused before reading its path.
                self.assertEqual(s.main(args + extra), 2)
        (self.root / s.JSON_PATHS[0]).unlink()
        with patch('builtins.print'):
            self.assertEqual(s.main(args), 2)

    def test_text_diagnostic_counts_agree_for_zero_one_and_many(self):
        target = self.root / ACCEPTANCE
        original = target.read_text()
        for command in ('check', 'link'):
            for count in (0, 1, 2):
                with self.subTest(command=command, count=count):
                    target.write_text(original + '\n`writer`\n' * count)
                    with patch('builtins.print') as output:
                        self.assertEqual(s.main([command, '--root', str(self.root), '--fixture']), int(count > 0))
                    noun = 'error' if count == 1 else 'errors'
                    self.assertIn(f'spec-docs: {count} {noun}, 0 warnings',
                                  [call.args[0] for call in output.call_args_list])
        target.write_text(original + '\n' + ' '.join(['word'] * 29) + '.\n')
        for command in ('check', 'link'):
            with self.subTest(command=command, warnings=1):
                with patch('builtins.print') as output:
                    self.assertEqual(s.main([command, '--root', str(self.root), '--fixture']), 0)
                self.assertIn('spec-docs: 0 errors, 1 warning',
                              [call.args[0] for call in output.call_args_list])

    def test_generation_replaces_stale_navigation_before_checking_freshness(self):
        target = self.root / 'docs/generated/example-demo.md'
        expected = target.read_bytes()
        target.write_bytes(expected + b'Stale manual output.\n')
        c = s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))
        self.assertEqual({d.code for d in s.check(c).errors}, {'D17'})
        with patch('builtins.print'):
            self.assertEqual(s.main(['generate', '--root', str(self.root), '--fixture']), 0)
        self.assertEqual(target.read_bytes(), expected)
        self.assertTrue(s.check(s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))).ok)

    def test_literal_trace_examples_do_not_reserve_historical_identities(self):
        target = self.root / SETTINGS
        target.write_text(target.read_text() + '\n```markdown\n<a id="req-fenced-only"></a>\n### Requirement: example\n```\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture: literal identity example')
        target.write_text(target.read_text().split('\n```markdown')[0])
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture: retire literal example')
        base = s.load_corpus(s.Snapshot.from_git(self.root, rev='HEAD', fixture=True))
        source = self.root / ACCEPTANCE
        source.write_text(source.read_text().replace('req-stale-revision', 'req-fenced-only'))
        candidate = s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))
        self.assertNotIn('D03', {d.code for d in s.check(candidate, base).errors})

    def test_retired_trace_identity_is_checked_against_base_history_only(self):
        # Retire both declarations without keeping tombstones in current source.
        target = self.root / ACCEPTANCE
        original = target.read_text()
        retired = original.replace('req-stale-revision', 'req-retired-replacement').replace(
            'test-stale-revision', 'test-retired-replacement')
        target.write_text(retired)
        manifest = self.root / s.JSON_PATHS[1]
        manifest.write_text(manifest.read_text().replace('stale-revision', 'retired-replacement'))
        # Keep the scenario identity consistent with the manifest.
        target.write_text(target.read_text().replace('id="stale-revision"', 'id="retired-replacement"'))
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture: retire identities')
        base = s.load_corpus(s.Snapshot.from_git(self.root, rev='HEAD', fixture=True))
        target.write_text(original)
        manifest.write_text(manifest.read_text().replace('retired-replacement', 'stale-revision'))
        candidate = s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))
        self.assertNotIn('D03', {d.code for d in s.check(candidate).errors})
        errors = s.check(candidate, base).errors
        self.assertTrue(any(d.code == 'D03' and 'retired' in d.message for d in errors), errors)

    def test_interrupted_multioutput_generation_is_visible_and_regenerable(self):
        manifest_path = self.root / s.JSON_PATHS[1]
        manifest_value = json.loads(manifest_path.read_bytes())
        manifest_value['documents'][0]['purpose'] = 'An updated purpose.'
        manifest_value['documents'][0]['navigation']['path'] = 'docs/generated/new-demo.md'
        manifest_value['inventory'].append(dict(path='docs/generated/example-demo.md', kind='generated'))
        old_attributes = (self.root / '.gitattributes').read_bytes()
        manifest_path.write_bytes(s.canonical(manifest_value))
        c = s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))
        outputs = s.generate_navigation(c)
        old = (self.root / 'docs/generated/example-demo.md').read_bytes()
        real_replace = s.os.replace
        count = 0
        def interrupted(source, destination):
            nonlocal count
            count += 1
            if count == 2:
                raise OSError('synthetic interrupted replacement')
            return real_replace(source, destination)
        with patch.object(s.os, 'replace', side_effect=interrupted):
            with self.assertRaisesRegex(s.SpecDocsError, 'interrupted replacement'):
                s.write_outputs(c, outputs)
        self.assertEqual((self.root / 'docs/generated/example-demo.md').read_bytes(), old)
        self.assertNotEqual((self.root / '.gitattributes').read_bytes(), old_attributes)
        self.assertIn(b'new-demo.md', (self.root / '.gitattributes').read_bytes())
        self.assertFalse((self.root / 'docs/generated/new-demo.md').exists())
        # Persist the authored change, then regenerate from a newly captured source.
        manifest = self.root / s.JSON_PATHS[1]
        manifest.write_bytes(s.canonical(c.manifest))
        broken = s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))
        self.assertIn('D17', {d.code for d in s.check(broken).errors})
        s.write_outputs(broken, s.generate_navigation(broken))
        self.assertTrue(s.check(s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))).ok)

    def test_snapshot_does_not_load_unrelated_binary_bytes(self):
        (self.root / 'asset.bin').write_bytes(b'large unrelated asset')
        self.git('add', 'asset.bin')
        self.git('commit', '-qm', 'fixture: asset')
        for args in ({}, {'staged': True}, {'rev': 'HEAD'}):
            snapshot = s.Snapshot.from_git(self.root, fixture=True, **args)
            self.assertIn('asset.bin', snapshot.tracked)
            self.assertNotIn('asset.bin', snapshot.files)
            self.assertTrue(s.check(s.load_corpus(snapshot)).ok)

    def test_generation_refuses_concurrent_attributes_edits(self):
        c = s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))
        output = s.generate_navigation(c)
        target = self.root / '.gitattributes'
        target.write_text(target.read_text() + 'authored text eol=lf\n')
        with self.assertRaisesRegex(s.SpecDocsError, 'authored destination differs'):
            s.write_outputs(c, output)
        self.assertIn('authored text', target.read_text())

    def test_unstaged_repair_cannot_hide_broken_index(self):
        target = self.root / ACCEPTANCE
        clean = target.read_text()
        target.write_text(clean.replace('[writer](#writer)', 'writer'))
        self.git('add', ACCEPTANCE)
        target.write_text(clean)
        staged = s.load_corpus(s.Snapshot.from_git(self.root, staged=True, fixture=True))
        working = s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))
        self.assertIn('D12', {d.code for d in s.check(staged).errors})
        self.assertTrue(s.check(working).ok)

    def test_commit_pack_ignores_dirty_bytes_and_snapshot_is_immutable(self):
        committed = s.Snapshot.from_git(self.root, rev='HEAD', fixture=True)
        initial = s.select_context(s.load_corpus(committed), {'version': 1, 'sections': ['example-demo#acceptance']})
        (self.root / ACCEPTANCE).write_text('Broken dirty source')
        again = s.select_context(s.load_corpus(s.Snapshot.from_git(self.root, rev='HEAD', fixture=True)), {'version': 1, 'sections': ['example-demo#acceptance']})
        self.assertEqual(initial.content, again.content)
        self.assertEqual(committed.files[ACCEPTANCE], miniature()[ACCEPTANCE])

    def test_symlinks_are_not_local_inputs(self):
        target = self.root / SETTINGS
        target.unlink()
        target.symlink_to(self.root / ACCEPTANCE)
        c = s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))
        self.assertIn('D05', {d.code for d in s.check(c).errors})

    def test_generation_preserves_prior_output_on_validation_failure(self):
        old = (self.root / 'docs/generated/example-demo.md').read_bytes()
        c = s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))
        with self.assertRaises(s.SpecDocsError):
            s.write_outputs(c, {SETTINGS: b'invalid source'})
        self.assertEqual((self.root / 'docs/generated/example-demo.md').read_bytes(), old)

    def test_commands_share_the_same_checker_and_exit_codes(self):
        script = Path(s.__file__).resolve()
        def invoke(*args):
            return subprocess.run([__import__('sys').executable, '-B', str(script), *args, '--root', str(self.root), '--fixture'], stdin=subprocess.DEVNULL, capture_output=True)
        self.assertEqual(invoke('check').returncode, 0)
        self.assertEqual(invoke('generate').returncode, 0)
        assignment = self.root / 'assignment.json'
        assignment.write_text(json.dumps({'version': 1, 'sections': ['example-demo#acceptance']}))
        result = invoke('context', '--assignment', str(assignment), '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreater(json.loads(result.stdout)['size_bytes'], 0)
        self.assertEqual(invoke('check', '--staged', '--rev', 'HEAD').returncode, 2)
        target = self.root / ACCEPTANCE
        target.write_text(target.read_text().replace('[writer](#writer)', 'writer'))
        self.assertEqual(invoke('check').returncode, 1)
        (self.root / s.JSON_PATHS[0]).unlink()
        self.assertEqual(invoke('check').returncode, 2)


    def test_repeated_sentence_diagnostic_never_echoes_credential_url(self):
        username, password = 'fixture' + '-user', 'fixture' + '-password'
        sentence = f'The synthetic endpoint https://{username}:{password}@example.invalid/path is used only for this example.'
        target = self.root / ACCEPTANCE
        target.write_text(target.read_text() + ('\n' + sentence + '\n') * 3)
        diagnostics = s.check(s.load_corpus(s.Snapshot.from_git(self.root, fixture=True)))
        repeated = [d for d in diagnostics.errors if d.code == 'D35']
        self.assertEqual(len(repeated), 1)
        self.assertEqual(repeated[0].path, ACCEPTANCE)
        self.assertGreater(repeated[0].line, 0)
        self.assertIn('3 times', repeated[0].message)
        self.assertIn('develop the example where introduced', repeated[0].message)
        outputs = [str(s.SpecDocsError(diagnostics)), json.dumps(diagnostics.to_dict())]
        for format_args in ([], ['--json']):
            stdout, stderr = io.StringIO(), io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                status = s.main(['check', '--root', str(self.root), '--fixture', *format_args])
            self.assertEqual(status, 1)
            outputs.extend([stdout.getvalue(), stderr.getvalue()])
        self.assertFalse(any(value in output for value in (username, password, sentence) for output in outputs),
                         'source prose escaped into checker diagnostics')


    def test_rejected_urls_never_expose_credentials_in_diagnostics_or_cli(self):
        # Synthetic values are assembled at runtime and never printed by assertions.
        username, password = 'fixture' + '-user', 'fixture' + '-password'
        target = self.root / ACCEPTANCE
        target.write_text(target.read_text() + f'\n[Remote](ftp://{username}:{password}@example.invalid/file)\n')
        c = s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))
        diagnostics = s.check(c)
        self.assertTrue(any(d.code == 'D06' for d in diagnostics.errors))
        outputs = [str(s.SpecDocsError(diagnostics)), json.dumps(diagnostics.to_dict())]
        for format_args in ([], ['--json']):
            stdout, stderr = io.StringIO(), io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                status = s.main(['check', '--root', str(self.root), '--fixture', *format_args])
            self.assertEqual(status, 1)
            outputs.extend([stdout.getvalue(), stderr.getvalue()])
        self.assertFalse(any(value in output for value in (username, password) for output in outputs),
                         'credential-bearing destination escaped into checker diagnostics')


    def test_history_filter_covers_accepted_anchor_whitespace(self):
        target = self.root / ACCEPTANCE
        original = target.read_text()
        declaration = original[original.index('<a id="req-stale-revision"'):original.index('<a id="acceptance-stale-failure"')]
        for index, spacing in enumerate(('  ', '\t', ' \t ')):
            identity = f'req-spaced-history-{index}'
            spaced = declaration.replace('<a id="req-stale-revision"', f'<a{spacing}id="{identity}"')
            target.write_text(original + spaced)
            self.git('add', ACCEPTANCE)
            self.git('commit', '-qm', 'fixture: accepted spaced anchor')
            target.write_text(original)
            self.git('add', ACCEPTANCE)
            self.git('commit', '-qm', 'fixture: retire spaced identity')
            base = s.load_corpus(s.Snapshot.from_git(self.root, rev='HEAD', fixture=True))
            target.write_text(original + spaced)
            candidate = s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))
            self.assertTrue(any(d.code == 'D03' and identity in d.message
                                for d in s.check(candidate, base).errors), spacing)
            target.write_text(original)


    def test_writers_refuse_lock_contention(self):
        import fcntl
        lock = self.root / '.tmp/spec-docs.lock'
        lock.parent.mkdir()
        c = s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))
        with lock.open('a+b') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(s.SpecDocsError, 'another spec-docs writer'):
                s.write_outputs(c, s.generate_navigation(c))
        s.write_outputs(c, s.generate_navigation(c))


    def test_writer_rechecks_destination_after_temporary_file_is_written(self):
        c = s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))
        outputs = s.generate_navigation(c)
        target = self.root / 'docs/generated/example-demo.md'
        original = s.os.fdopen
        def edited(*args, **kwargs):
            stream = original(*args, **kwargs)
            if args[1] == 'wb':
                target.write_bytes(b'A concurrent destination edit.\n')
            return stream
        with patch.object(s.os, 'fdopen', side_effect=edited):
            with self.assertRaisesRegex(s.SpecDocsError, 'destination differs'):
                s.write_outputs(c, outputs)
        self.assertEqual(target.read_bytes(), b'A concurrent destination edit.\n')


    def test_retirement_includes_registration_without_anchor_edits(self):
        target = self.root / ACCEPTANCE
        original = target.read_text()
        manifest = self.root / s.JSON_PATHS[1]
        registered = manifest.read_bytes()
        value = json.loads(registered)
        value['inventory'] = [entry for entry in value['inventory'] if entry['path'] != ACCEPTANCE]
        value['inventory'].append(dict(path=ACCEPTANCE, kind='preserved'))
        value['documents'] = []
        manifest.write_bytes(s.canonical(value))
        self.git('checkout', '--orphan', 'adoption')
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture: existing unregistered declarations')
        manifest.write_bytes(registered)
        self.git('add', s.JSON_PATHS[1])
        self.git('commit', '-qm', 'fixture: register without anchor edits')
        # Delete the registered source without adding any anchor lines.
        target.unlink()
        manifest.write_bytes(s.canonical(value))
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture: delete registered source')
        base = s.load_corpus(s.Snapshot.from_git(self.root, rev='HEAD', fixture=True))
        target.write_text(original)
        manifest.write_bytes(registered)
        candidate = s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))
        errors = s.check(candidate, base).errors
        for identity in ('req-stale-revision', 'test-stale-revision'):
            self.assertTrue(any(d.code == 'D03' and identity in d.message for d in errors), errors)


    def test_retirement_includes_heading_only_requirement_promotion(self):
        target = self.root / ACCEPTANCE
        original = target.read_text()
        declaration = original[original.index('<a id="req-stale-revision"'):original.index('<a id="acceptance-stale-failure"')]
        promoted = declaration.replace('req-stale-revision', 'req-promoted-history')
        target.write_text(original + promoted.replace('### Requirement: stale-revision', '### Draft obligation'))
        self.git('add', ACCEPTANCE)
        self.git('commit', '-qm', 'fixture: anchored draft heading')
        target.write_text(original + promoted)
        self.git('add', ACCEPTANCE)
        self.git('commit', '-qm', 'fixture: promote heading without anchor edits')
        target.write_text(original)
        self.git('add', ACCEPTANCE)
        self.git('commit', '-qm', 'fixture: retire promoted requirement')
        base = s.load_corpus(s.Snapshot.from_git(self.root, rev='HEAD', fixture=True))
        target.write_text(original + promoted)
        candidate = s.load_corpus(s.Snapshot.from_git(self.root, fixture=True))
        self.assertNotIn('D03', {d.code for d in s.check(candidate).errors})
        self.assertTrue(any(d.code == 'D03' and 'req-promoted-history' in d.message
                            for d in s.check(candidate, base).errors))


class RecognitionTests(CorpusFixture, unittest.TestCase):
    """Recognition and rejected-form diagnostics equal a scan with every pattern."""

    ENTITIES = {
        "e.log-group": ("Log group", ["log group", "group limit"], ["LOG_GROUP"]),
        "e.group-limit": ("Group limit", ["group limit", "limit"], ["limit", "Limit"]),
        "e.kit": ("Kit", ["kit", "ski kit", "sign", "file id"], ["Kit"]),
        "e.unicode": ("Naïve set", ["naïve set", "Kelvin", "a a"], ["ſet"]),
        "e.punctuation": (".env", ["x-ray", "c++", "max_bytes", "v2 api", "§"], ["--json"]),
    }
    TEXTS = [
        "Log group limit and LOG_GROUP limit",  # overlapping phrases; one span for two entities
        "the group limit; Limit, LIMIT and limit",  # phrases beside case-sensitive symbols
        "KIT and kIt; ſIGN, ſign; fİle İD, FıLE ıd",  # case equivalents of k, s and i
        "kelvin, Kelvin, KELVIN, Kelvin scale",
        "NAÏVE SET and naïve ſet; ſet; set",
        "a a a, a a",  # a phrase overlapping itself
        ".env, x-ray, C++ code, MAX_BYTES, V2 API, § 2, --json, kits, ski kit",
        "kits _kit kit_ kit2 2kit",  # word boundaries
        "",
    ]
    SWAPS = {"k": "K", "K": "K", "s": "ſ", "S": "ſ", "i": "ı", "I": "İ", "a": "A", "e": "E"}

    def mixed(self, pieces, separators, count):
        """Yield seeded texts that join pieces and swap some letters for case equivalents."""
        rng = random.Random(196)
        for _ in range(count):
            text = "".join(rng.choice(pieces) + rng.choice(separators) for _ in range(rng.randint(1, 6)))
            yield "".join(self.SWAPS.get(c, c) if rng.random() < 0.2 else c for c in text)

    def test_recognition_matches_a_scan_with_every_pattern(self):
        corpus = bare_corpus(self.ENTITIES)
        pieces = [*self.TEXTS, *(p for e in self.ENTITIES.values() for group in e for p in ([group] if isinstance(group, str) else group))]
        hits = 0
        for text in [*self.mixed(pieces, ["", " ", "_", "-", ".", ", ", "\n", "x"], 3000), *self.TEXTS]:
            expected = scan_every_pattern(corpus, text)
            self.assertEqual(s.recognized(corpus, text), expected, text)
            hits += len(expected)
        self.assertGreater(hits, 3000)
        spans = {m[:3] for m in s.recognized(corpus, self.TEXTS[0])}
        self.assertTrue({(4, 15, "e.log-group"), (4, 15, "e.group-limit"), (0, 9, "e.log-group")} <= spans, spans)
        self.assertEqual({m[2] for m in s.recognized(corpus, self.TEXTS[2])}, {"e.kit"})

    def test_case_equivalent_code_points_are_recognized_both_ways(self):
        pairs = case_equivalents()
        self.assertTrue({("k", "K"), ("s", "ſ"), ("i", "ı"), ("i", "İ")} <= set(pairs), pairs)
        for ascii_character, other in pairs:
            with self.subTest(ascii=ascii_character, other=hex(ord(other))):
                corpus = bare_corpus({
                    "e.ascii": (ascii_character, [f"{ascii_character}q{ascii_character}", f"q {ascii_character}"], []),
                    "e.other": (other, [f"{other}q{other}", f"q {other}"], [])})
                for identity, spelled in (("e.ascii", other), ("e.other", ascii_character)):
                    text = f"{spelled}, {spelled}q{spelled} and q {spelled}."
                    found = s.recognized(corpus, text)
                    self.assertEqual(found, scan_every_pattern(corpus, text), text)
                    self.assertEqual(len({m[:2] for m in found if m[2] == identity}), 3, (identity, text, found))
        # A character that cannot continue a word but lowercases to an ASCII letter or digit still bounds a phrase.
        word = re.compile(r"\w")
        corpus = bare_corpus({"e.kit": ("Kit", ["kit"], [])})
        for boundary in (c for c in map(chr, range(0x110000)) if not 0xD800 <= ord(c) < 0xE000
                         and not word.match(c) and re.search(r"[A-Za-z0-9]", c.lower())):
            text = f"{boundary}kit{boundary}"
            self.assertEqual(s.recognized(corpus, text), scan_every_pattern(corpus, text), hex(ord(boundary)))

    def test_rejected_form_diagnostics_match_a_scan_with_every_form(self):
        rejected = {"example.writer": [("kit maker", False), ("Kelvin gauge", False), ("SIGN off", True)],
                    "example.acceptance": [("file id", False), ("ſet up", False)]}
        def add(value):
            for identity, forms in rejected.items():
                value["entities"][identity]["rejected_forms"].extend(
                    dict(text=text, replacement="x", reason="Fixture.", **({"case_sensitive": True} if exact else {}))
                    for text, exact in forms)
        metadata(self.paths, s.JSON_PATHS[0], add)
        forms = [text for group in rejected.values() for text, _ in group]
        paragraphs = sorted(set(self.mixed([*forms, "plain words", "xkit maker", "kit makers"], [" ", ", ", " and "], 400)))
        paragraphs = [" ".join(p.split()) for p in paragraphs if p.strip()]
        lines = self.paths[ACCEPTANCE].decode().count("\n")
        self.paths[ACCEPTANCE] += "".join(f"\nNote {p}\n" for p in paragraphs).encode()
        candidate = corpus(self.paths)
        expected = set()
        for number, paragraph in enumerate(paragraphs):
            for identity, entity in candidate.entities.items():
                for form in entity["rejected_forms"]:
                    flags = 0 if form.get("case_sensitive") else re.I
                    if re.search(r"(?<!\w)" + re.escape(form["text"]) + r"(?!\w)", f"Note {paragraph}", flags):
                        expected.add((lines + 2 + 2 * number, f"rejected form for entity '{identity}'; use its registered replacement"))
        actual = {(d.line, d.message) for d in s.check(candidate).errors if d.code == "D13"}
        self.assertEqual(actual, expected)
        self.assertGreater(len(expected), 100)


class LiteralAnnotationTests(CorpusFixture, unittest.TestCase):
    """Each literal example needs a home link beside it, across only blank container lines."""

    LAYOUTS = {
        "after": ("```text\nwriter\n```\n\n**Entities in this example:** [Writer](#writer).\n", False),
        "before": ("**Entities in this example:** [Writer](#writer).\n\n\n```text\nwriter\n```\n", False),
        "quoted": ("> ```text\n> writer\n> ```\n>\n> **Entities in this example:** [Writer](#writer).\n", False),
        "separated": ("```text\nwriter\n```\n\nUnrelated explanation.\n\n**Entities in this example:** [Writer](#writer).\n", True),
        "missing": ("```text\nwriter\n```\n", True),
    }

    def document(self, count):
        """Insert count literal examples in rotating layouts; return the lines expected to need a link."""
        start = self.paths[ACCEPTANCE].decode().split("**Procedure: demonstrate")[0].count("\n")
        blocks, expected = [], []
        for number in range(count):
            block, unlinked = list(self.LAYOUTS.values())[number % len(self.LAYOUTS)]
            if unlinked:
                expected.append(start + sum(b.count("\n") for b in blocks) + 1)
            blocks.append(block + "\nUnrelated explanation.\n\n")
        edit(self.paths, ACCEPTANCE, "**Procedure: demonstrate", "".join(blocks) + "**Procedure: demonstrate")
        return corpus(self.paths), expected

    def test_many_examples_each_need_their_own_adjacent_link(self):
        candidate, expected = self.document(250)
        errors = s.check(candidate).errors
        self.assertEqual([d.line for d in errors if d.code == "D12"], expected)
        self.assertEqual({d.code for d in errors}, {"D12"})

    def test_check_time_grows_linearly_with_literal_examples(self):
        # Protects literal annotation lookups from work that grows with the whole document per example.
        # With 1000 and 4000 annotated examples, a linear check takes about 3.8 times as long on the larger
        # document. A scan of every link per example takes about 14 times as long, and copying the
        # document's line counts in every lookup about 7.5 times. A margin of 6 keeps the linear check at
        # two thirds of it and both regressions above it. Each sample checks a freshly parsed corpus, so
        # the first check, which builds the lookup indexes, is timed; parsing stays outside the timer.
        block = "```text\nwriter\n```\n\n**Entities in this example:** [Writer](#writer).\n\nUnrelated explanation.\n\n"
        def best(count):
            paths = self.clean.copy()
            edit(paths, ACCEPTANCE, "**Procedure: demonstrate", block * count + "**Procedure: demonstrate")
            runs = []
            for _ in range(3):
                candidate = corpus(paths)
                started = time.perf_counter()
                result = s.check(candidate)
                runs.append(time.perf_counter() - started)
            self.assertTrue(result.ok, result.errors[:3])
            return min(runs)
        small, large = best(1000), best(4000)
        print(f"literal examples: 4x the examples took {large / small:.2f}x as long")
        self.assertLess(large / small, 6, (small, large))



if __name__ == "__main__":
    unittest.main()
