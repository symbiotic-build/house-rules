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

class LinkTests(CorpusFixture, unittest.TestCase):
    def test_link_inserts_only_missing_unambiguous_body_uses(self):
        edit(self.paths, ACCEPTANCE, '[writer](#writer)', 'writer')
        before = self.paths[ACCEPTANCE]
        self.assertIn('D12', self.codes())
        self.paths.update(s.link_missing(corpus(self.paths)))
        self.assertNotEqual(self.paths[ACCEPTANCE], before)
        self.assertTrue(s.check(corpus(self.paths)).ok)
        self.assertEqual(s.link_missing(corpus(self.paths)), {})

    def test_link_prunes_repeats_per_level_two_scope_preserving_label_markup(self):
        self.paths[ACCEPTANCE] += b'\n<a id="repeats"></a>\n## Repeats\n\n[writer](#writer), [**Writer**](acceptance.md#writer).\n\n### Deeper\n\n[writer](#writer).\n\n<a id="next-scope"></a>\n## Next scope\n\n[writer](#writer), [writer](#writer).\n'
        before = self.paths[ACCEPTANCE]
        self.assertEqual(s.link_missing(corpus(self.paths)), {})
        self.paths.update(s.link_missing(corpus(self.paths), prune_repeats=True))
        self.assertNotEqual(before, self.paths[ACCEPTANCE])
        self.assertIn(b'[writer](#writer), **Writer**.', self.paths[ACCEPTANCE])
        self.assertIn(b'### Deeper\n\nwriter.', self.paths[ACCEPTANCE])
        self.assertIn(b'## Next scope\n\n[writer](#writer), writer.', self.paths[ACCEPTANCE])
        self.assertTrue(s.check(refresh(self.paths)).ok)
        self.assertEqual(s.link_missing(corpus(self.paths), prune_repeats=True), {})

    def test_link_pruning_exclusions(self):
        cases = {
            'headings': '### [writer](#writer)\n',
            'tables': '| Owner |\n|---|\n| [writer](#writer) |\n',
            'fenced literals': '```markdown\n[writer](#writer)\n```\n',
            'indented literals': '    [writer](#writer)\n',
            'example annotations': '**Entities in this example:** [writer](#writer).\n',
            'digit labels': '[writer 2](#writer).\n',
            'code labels': '[`writer`](#writer).\n',
            'deliberate wording': '[the author](#writer).\n',
            'inline literals': '`[writer](#writer)`\n',
        }
        # Registered numeric forms prove that the value exclusion precedes form matching.
        metadata(self.paths, s.JSON_PATHS[0], lambda v: v['entities']['example.writer']['forms'].append('writer 2'))
        for name, protected in cases.items():
            with self.subTest(exclusion=name):
                paths = self.paths.copy()
                paths[ACCEPTANCE] += ('\n<a id="protected"></a>\n## Protected\n\n[writer](#writer).\n\n' + protected
                                      + '\nA separate paragraph intervenes.\n\n[writer](#writer).\n').encode()
                outputs = s.link_missing(corpus(paths), prune_repeats=True)
                self.assertIn(protected.encode(), outputs[ACCEPTANCE])
                self.assertTrue(outputs[ACCEPTANCE].endswith(b'\nwriter.\n'))

    def test_link_pruning_keeps_literal_annotations_and_distinct_fact_homes(self):
        self.paths[ACCEPTANCE] += b'\n<a id="annotations"></a>\n## Annotations\n\n[writer](#writer).\n\n```text\nwriter\n```\n\nThe [writer](#writer) handles this example.\n\n[commit capacity](settings.md#commit-capacity), [commit capacity](settings.md#commit-capacity-default), [commit capacity](settings.md#commit-capacity-default).\n'
        self.paths.update(s.link_missing(corpus(self.paths), prune_repeats=True))
        self.assertIn(b'The [writer](#writer) handles this example.', self.paths[ACCEPTANCE])
        self.assertIn(b'[commit capacity](settings.md#commit-capacity), [commit capacity](settings.md#commit-capacity-default), commit capacity.', self.paths[ACCEPTANCE])
        self.assertTrue((result := s.check(refresh(self.paths))).ok, result.errors)

    def test_link_pruning_includes_newly_inserted_first_links(self):
        self.paths[ACCEPTANCE] += b'\n<a id="missing-first"></a>\n## Missing first\n\nwriter, [writer](#writer).\n'
        self.paths.update(s.link_missing(corpus(self.paths), prune_repeats=True))
        self.assertTrue(self.paths[ACCEPTANCE].endswith(b'[writer](#writer), writer.\n'))
        self.assertTrue(s.check(refresh(self.paths)).ok)

    def test_link_pruning_keeps_first_registered_use_after_deliberate_wording(self):
        self.paths[ACCEPTANCE] += b'\n<a id="wording"></a>\n## Wording\n\n[the author](#writer), [writer](#writer), [writer](#writer).\n'
        self.paths.update(s.link_missing(corpus(self.paths), prune_repeats=True))
        self.assertTrue(self.paths[ACCEPTANCE].endswith(b'[the author](#writer), [writer](#writer), writer.\n'))
        self.assertTrue(s.check(refresh(self.paths)).ok)

    def test_link_leaves_headings_code_literals_existing_links_and_ambiguity(self):
        self.paths[ACCEPTANCE] += b'\n### Writer\n\n`writer`\n\n```text\nwriter\n```\n\n[writer](#acceptance)\n'
        before = self.paths[ACCEPTANCE]
        self.assertEqual(s.link_missing(corpus(self.paths)), {})
        self.assertEqual(self.paths[ACCEPTANCE], before)
        metadata(self.paths, s.JSON_PATHS[0], lambda v: v['entities']['example.acceptance']['forms'].append('writer'))
        self.paths[ACCEPTANCE] += b'\nwriter\n'
        self.assertEqual(s.link_missing(corpus(self.paths)), {})
        self.assertIn('W04', {d.code for d in s.check(corpus(self.paths)).warnings})
        self.assertNotIn('D12', self.codes())

    def test_link_preserves_markdown_and_links_only_first_uses_in_lists_quotes_and_tables(self):
        extra = '\n## More uses\n\n> writer &amp; **writer**\n\n- writer and writer.\n\n## Table uses\n\n| Item | Owner |\n|---|---|\n| label \\| writer | writer |\n| [writer](#writer) | writer |\n'
        edit(self.paths, ACCEPTANCE, '<a id="writer"></a>', extra + '\n<a id="writer"></a>')
        self.paths.update(s.link_missing(corpus(self.paths)))
        text = self.paths[ACCEPTANCE].decode()
        self.assertIn('> [writer](#writer) &amp; **writer**', text)
        self.assertIn('- writer and writer.', text)
        self.assertIn('| label \\| [writer](#writer) | writer |', text)
        self.assertIn('| [writer](#writer) | writer |', text)
        self.assertNotIn('D12', self.codes())
        self.assertEqual(s.link_missing(corpus(self.paths)), {})

    def test_code_path_and_selector_links_do_not_trigger_d12(self):
        self.paths['crates/my-writer-crate/src/lib.rs'] = b'pub fn ok() {}\n'
        self.paths['crates/my-writer-crate/tests/suite.rs'] = b'#[test]\nfn test_ok() {}\n'
        self.paths[ACCEPTANCE] += (
            b'\n<a id="path-links"></a>\n## Path links\n\n'
            b'Source: [crates/my-writer-crate/src/lib.rs](../../crates/my-writer-crate/src/lib.rs) '
            b'and [crates/my-writer-crate/tests/suite.rs::test_ok](../../crates/my-writer-crate/tests/suite.rs).\n'
        )
        self.assertTrue((res := s.check(refresh(self.paths))).ok, res.errors)
        # Context selection must not treat substrings inside path/selector links as entity uses.
        ctx_paths = self.paths.copy()
        metadata(ctx_paths, s.JSON_PATHS[1], lambda v: v['documents'][0]['sections'].append(dict(
            id='path-links', path=ACCEPTANCE, anchor='path-links', roles=[],
            summary='Cite source paths.', prerequisites=[], explanatory_dependencies=[])))
        ctx = s.select_context(refresh(ctx_paths), {'version': 1, 'sections': ['example-demo#path-links']})
        self.assertNotIn('example.writer', ctx.manifest['included'])
        self.assertNotIn('example.writer', ctx.manifest['inclusion_reasons'])
        # Path links must not satisfy a later plain prose first use in the same section.
        prose_paths = self.paths.copy()
        prose_paths[ACCEPTANCE] += b'\nThe writer runs later.\n'
        self.assertIn('D12', {d.code for d in s.check(corpus(prose_paths)).errors})
        # A prose label pointing to a code file still fails D12 as wrong-target.
        wrong_paths = self.paths.copy()
        wrong_paths[ACCEPTANCE] += b'\nSee [writer](../../crates/my-writer-crate/src/lib.rs).\n'
        self.assertIn('D12', {d.code for d in s.check(corpus(wrong_paths)).errors})

    def test_literal_home_links_can_be_in_adjacent_explanatory_prose(self):
        for quote in ('', '> '):
            with self.subTest(quote=quote):
                self.paths = self.clean.copy()
                example = ('[Writer](#writer) is the actor shown below.\n\n```text\nwriter\n```\n')
                example = '\n'.join(quote + line for line in example.splitlines()) + '\n\n'
                edit(self.paths, ACCEPTANCE, '**Procedure: demonstrate', example + '**Procedure: demonstrate')
                self.assertNotIn('D12', self.codes())
                refresh(self.paths)
                self.assertTrue(s.check(corpus(self.paths)).ok)
                # A link for one block cannot cover a later block across unrelated prose.
                self.paths[ACCEPTANCE] += b'\nUnrelated explanation.\n\n```text\nwriter\n```\n'
                self.assertIn('D12', self.codes())

    def test_inbound_links_from_other_markdown_are_checked(self):
        self.paths['CHANGELOG.md'] = b'[Retired section](docs/example/acceptance.md#gone)\n'
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['inventory'].append(
            dict(path='CHANGELOG.md', kind='other', reason='Change history.')))
        self.assertIn('D06', self.codes())
        edit(self.paths, 'CHANGELOG.md', '#gone', '#writer')
        self.assertTrue(s.check(refresh(self.paths)).ok)

    def test_failure_verification_requires_a_resolving_link(self):
        edit(self.paths, ACCEPTANCE, '**Verification:** [Stale request](#test-stale-revision).',
             '**Verification:** checked manually.')
        self.red_green('D30')

    def test_fact_status_and_linked_basis_are_required(self):
        edit(self.paths, SETTINGS, '| 4 MiB | specified | [Fixture](#fixture-decision) |', '| 4 MiB | | Fixture |')
        self.red_green("D02")

    def test_fact_key_and_owner_name_are_descriptive_links(self):
        for label in ("default", "commit capacity", "commit_max_documents", "Commit capacity"):
            paths = self.clean.copy()
            edit(paths, SETTINGS, 'Its provisional default borrows the [default]', f'Its provisional default borrows the [{label}]')
            self.assertTrue(s.check(refresh(paths)).ok, label)


    def test_requirement_needs_linked_acceptance_test(self):
        edit(self.paths, ACCEPTANCE, '**Tests:** [Stale request](#test-stale-revision).', '**Tests:** None.')
        self.red_green("D11")

    def test_acceptance_test_needs_linked_requirement(self):
        edit(self.paths, ACCEPTANCE, '**Requirements:** [Stale-revision requirement](#req-stale-revision).', '**Requirements:** None.')
        self.red_green("D28")

    def test_first_use_requires_direct_home_link(self):
        edit(self.paths, ACCEPTANCE, 'The [writer](#writer) performs', 'The writer performs')
        self.red_green("D12")

    def test_later_link_does_not_satisfy_first_use_in_same_paragraph(self):
        edit(self.paths, ACCEPTANCE, 'The [writer](#writer) performs', 'The writer asks the [writer](#writer) and performs')
        self.red_green("D12")

    def test_repeated_uses_before_home_share_level_two_first_use_scope(self):
        edit(self.paths, ACCEPTANCE, 'defines the refusal.',
             'defines the refusal. The writer refuses it.\n\n### More detail\n\nThe writer retains it.')
        self.assertNotIn('D12', self.codes())
        self.assertEqual(s.link_missing(corpus(self.paths)), {})

    def test_repeated_uses_of_home_in_another_document_share_first_use_scope(self):
        other = 'docs/other.md'
        def add_document(value):
            document = copy.deepcopy(value['documents'][0])
            document.update(id='other', status='draft', scenarios=[],
                            navigation={'path': 'docs/generated/other.md'},
                            sections=[{'id': 'main', 'path': other, 'anchor': 'other',
                                       'roles': ['tour', 'mechanism', 'requirements', 'decisions', 'questions', 'reference', 'acceptance'],
                                       'summary': 'Follow requests across document boundaries.',
                                       'prerequisites': [], 'explanatory_dependencies': []}])
            document.pop('approval')
            value['documents'].append(document)
            value['inventory'].append({'path': other, 'kind': 'specification'})
        metadata(self.paths, s.JSON_PATHS[1], add_document)
        metadata(self.paths, s.JSON_PATHS[0], lambda v: v['entities']['example.writer']['scope'].append('other'))
        self.paths[other] = b'<a id="other"></a>\n# Other\n\nThe [writer](example/acceptance.md#writer) checks it. The writer retains it.\n\n### Detail\n\nThe writer refuses it.\n'
        checked = s.check(refresh(self.paths))
        self.assertTrue(checked.ok, checked.errors)
        self.assertEqual(s.link_missing(corpus(self.paths)), {})
        self.paths[other] += b'\n## Next use\n\nThe writer checks it. The writer retains it.\n'
        self.assertEqual(len(self.codes_for('D12')), 1)
        self.paths.update(s.link_missing(corpus(self.paths)))
        self.assertIn(b'The [writer](example/acceptance.md#writer) checks it. The writer retains it.', self.paths[other])
        self.assertNotIn('D12', self.codes())
        self.assertEqual(s.link_missing(corpus(self.paths)), {})

    def test_link_preserves_authored_repeated_links_before_and_after_home(self):
        for path, target in ((ACCEPTANCE, '#writer'), (SETTINGS, 'acceptance.md#writer')):
            with self.subTest(path=path):
                self.paths = self.clean.copy()
                extra = f'\n## More uses\n\nwriter and [writer]({target}) and [writer]({target}).\n'
                if path == ACCEPTANCE:
                    edit(self.paths, path, '<a id="writer"></a>', extra + '\n<a id="writer"></a>')
                else:
                    self.paths[path] += extra.encode()
                self.paths.update(s.link_missing(corpus(self.paths)))
                self.assertIn(f'[writer]({target}) and [writer]({target}) and [writer]({target}).'.encode(), self.paths[path])
                self.assertEqual(s.link_missing(corpus(self.paths)), {})

    def test_subsections_share_level_two_first_use_scope(self):
        edit(self.paths, ACCEPTANCE, '### Relations', 'The [writer](#writer) checks it.\n\n### More\n\nThe writer refuses it.\n\n#### Detail\n\nThe writer retains it.\n\n### Relations')
        self.assertTrue(s.check(refresh(self.paths)).ok)

    def test_level_two_sections_restart_first_use(self):
        self.paths[ACCEPTANCE] += b'\n<a id="another"></a>\n## Another\n\nThe writer refuses it.\n'
        self.red_green('D12')

    def test_heading_mentions_do_not_license_body_uses(self):
        edit(self.paths, ACCEPTANCE, '### Relations', '### Writer behavior\n\nThe writer refuses it.\n\n### Relations')
        errors = s.check(corpus(self.paths)).errors
        uses = [d for d in errors if d.code == 'D12']
        self.assertEqual(len(uses), 1)
        self.assertEqual(uses[0].line, self.paths[ACCEPTANCE].decode().splitlines().index('The writer refuses it.') + 1)
        edit(self.paths, ACCEPTANCE, 'The writer refuses it.', 'The [writer](#writer) refuses it.')
        self.assertTrue(s.check(refresh(self.paths)).ok)

    def test_links_in_headings_are_refused(self):
        edit(self.paths, ACCEPTANCE, '### Relations', '### [Writer](#writer) relations')
        self.red_green('D33')

    def test_table_links_may_repeat_after_the_home(self):
        edit(self.paths, ACCEPTANCE, '### Relations', '### Mentions\n\n| Use | Meaning |\n|---|---|\n| [Writer](#writer) | First use here |\n| Writer | Repeated use |\n\n### Relations')
        self.assertTrue(s.check(refresh(self.paths)).ok)

    def test_wrong_target_is_not_a_home_link(self):
        edit(self.paths, ACCEPTANCE, '[writer](#writer)', '[writer](#acceptance-section)')
        self.red_green("D12")

    def test_forward_prerequisite_requires_direct_link(self):
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v["documents"][0]["sections"][0].update(prerequisites=["example-demo#settings"]))
        self.red_green("D16")
        edit(self.paths, ACCEPTANCE, 'This tour follows', 'See [settings](settings.md#settings-section).\nThis tour follows')
        self.assertTrue(s.check(refresh(self.paths)).ok)

    def test_literal_examples_need_adjacent_links_for_each_block(self):
        new = '```text\nwriter\n```\n\n**Entities in this example:** [Writer](#writer).\n\n'
        edit(self.paths, ACCEPTANCE, '**Procedure: demonstrate', new + '**Procedure: demonstrate')
        self.assertTrue(s.check(refresh(self.paths)).ok)
        edit(self.paths, ACCEPTANCE, '**Entities in this example:** [Writer](#writer).', '**Unrelated:** Writer.')
        self.red_green("D12")

    def test_unambiguous_registered_form_and_symbol_require_home_links(self):
        for text in ('writer', 'commit_max_documents'):
            with self.subTest(text=text):
                paths = self.clean.copy()
                paths[ACCEPTANCE] += f'\n<a id="use"></a>\n## Use\n\n{text}\n'.encode()
                diagnostics = s.check(corpus(paths))
                self.assertEqual({d.code for d in diagnostics.errors}, {'D12'})
                self.assertNotIn('W04', {d.code for d in diagnostics.warnings})
                outputs = s.link_missing(corpus(paths))
                if text == 'writer':
                    self.assertIn('[writer](#writer)', outputs[ACCEPTANCE].decode())
                    paths.update(outputs)
                else:
                    self.assertEqual(outputs, {})  # Code symbols need an author link.
                    edit(paths, ACCEPTANCE, '\ncommit_max_documents\n',
                         '\n[commit_max_documents](settings.md#commit-capacity)\n')
                self.assertTrue(s.check(refresh(paths)).ok)

    def test_link_and_generate_preserve_explicit_blockquote_prefixes(self):
        self.paths[ACCEPTANCE] += '\n<a id="ownership"></a>\n## Ownership\n\n> **Detail — ownership**\n> The writer handles this example.\n> More detail follows.\n>\n> A separate paragraph.\n'.encode()
        outputs = s.link_missing(corpus(self.paths))
        self.assertIn(b'> The [writer](#writer)', outputs[ACCEPTANCE])
        self.paths.update(outputs)
        linked = self.paths[ACCEPTANCE]
        c = refresh(self.paths)
        self.assertEqual(self.paths[ACCEPTANCE], linked)
        self.assertTrue((result := s.check(c)).ok, result.errors)
        self.assertNotIn('W07', {d.code for d in s.check(c).warnings})
        self.assertEqual(s.link_missing(c), {})
        self.assertEqual(s.generate_navigation(c), s.generate_navigation(corpus(self.paths)))

    def test_implementation_links_resolve_files_and_leave_code_selectors_to_review(self):
        self.paths['tests/example.py'] = b'# Selector existence belongs to the later pass.\n'
        self.paths['tests/other.py'] = b'# Another test file.\n'
        self.implementation('[tests/example.py::Suite::test_refusal](../../tests/example.py), '
                            '[tests/other.py::test_other](../../tests/other.py)')
        self.assertTrue(s.check(refresh(self.paths)).ok)
        del self.paths['tests/other.py']
        self.red_green('D06')

    def test_implementation_requires_only_file_and_selector_links(self):
        invalid = ('None; no executable yet.', '', 'tests/example.py::test_refusal',
                   '[Executable test](../../tests/example.py)',
                   '[tests/example.py::](../../tests/example.py)',
                   '[tests/example.py:: test_refusal](../../tests/example.py)',
                   '[tests/example.py::test_refusal ](../../tests/example.py)',
                   '[tests/example.py::test_refusal](../../tests/example.py#test_refusal)',
                   '[tests/example.py::test_refusal](../../tests/example.py?test=refusal)',
                   '[tests/example.py::test_refusal](https://example.com/test.py)',
                   '[tests/wrong.py::test_refusal](../../tests/example.py)',
                   '[tests/example.py::test_refusal](../../tests/example.py).',
                   '[tests/example.py::test_refusal](../../tests/example.py) and more',
                   '[tests/example.py::test_refusal](../../tests/example.py), prose',
                   '[tests/example.py::test_refusal](../../tests/example.py) '
                   '[tests/example.py::test_other](../../tests/example.py)')
        for value in invalid:
            with self.subTest(value=value):
                self.paths = self.clean.copy()
                self.paths['tests/example.py'] = b'def test_refusal(): pass\n'
                self.implementation(value)
                self.red_green('D02')

    def test_cross_document_value_links_obey_entity_scope(self):
        self.paths['docs/foreign.md'] = b'<a id="foreign"></a>\n# Foreign\n\nUse [1024](example/settings.md#commit-capacity-default).\n'
        def add_document(manifest):
            manifest['inventory'].append({'path': 'docs/foreign.md', 'kind': 'specification'})
            manifest['documents'].append(dict(id='foreign', title='Foreign', status='draft', purpose='Show scope.', audience='Readers.', scope='One example.', non_goals='Other examples.', navigation={'path': 'docs/generated/foreign.md'}, sections=[dict(id='main', path='docs/foreign.md', anchor='foreign', roles=corpus(self.clean).contract['roles'], summary='Scope example.', prerequisites=[], explanatory_dependencies=[])], scenarios=[]))
        metadata(self.paths, s.JSON_PATHS[1], add_document)
        self.red_green('D07')


class ReadabilityTests(CorpusFixture, unittest.TestCase):
    def test_declaration_ignores_blockquoted_detail_fields_only(self):
        edit(self.paths, ACCEPTANCE, '**Purpose:** Follow',
             '> **Detail — input:**\n>\n> **Inputs:** A concrete request.\n>\n> **Nested:** More detail.\n\n**Purpose:** Follow')
        self.assertNotIn('D02', self.codes())
        declaration = corpus(self.paths).declarations['example-demo#stale-revision']
        self.assertEqual(declaration['fields']['Inputs'][0], 'Expected revision 7; current revision 8.')
        self.assertNotIn('Nested', declaration['fields'])
        self.paths[ACCEPTANCE] += b'\n**Unexpected:** Still a malformed field.\n'
        self.assertIn('D02', self.codes())

    def test_chapter_filename_matches_first_heading_slug(self):
        edit(self.paths, SETTINGS, '# Settings', '# Unrelated title')
        self.red_green('D34')

    def test_summary_explains_more_than_title_or_generic_verb(self):
        for summary in ('Acceptance.', 'Understand Acceptance.',
                        'Learn about acceptance', 'Read about acceptance',
                        'Overview of acceptance', 'Acceptance acceptance'):
            with self.subTest(summary=summary):
                self.paths = self.clean.copy()
                metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0]['sections'][0].update(summary=summary))
                self.red_green('D36')

    def test_three_repeated_sentences_fail_with_whitespace_normalization(self):
        sentence = 'The displayed capacity comes from the single declared batch value.'
        self.paths[SETTINGS] += ('\n' + sentence + '\n\n' + sentence.replace(' ', '\n') + '\n').encode()
        self.assertNotIn('D35', self.codes())
        self.paths[ACCEPTANCE] += ('\n' + sentence + '\n').encode()
        self.red_green('D35')

    def test_numbered_headings_are_refused_without_changing_anchors(self):
        for prefix in ('1. ', '4.1 ', '4.1.2 ', '1\\. ', '§ ', '§4.1 '):
            with self.subTest(prefix=prefix):
                self.paths = self.clean.copy()
                edit(self.paths, ACCEPTANCE, '## Writer', '## ' + prefix + 'Writer')
                self.assertIn('D32', self.codes())
                edit(self.paths, ACCEPTANCE, '## ' + prefix + 'Writer', '## Writer')
                self.assertTrue(s.check(refresh(self.paths)).ok)

    def test_unnumbered_heading_can_start_with_a_quantity(self):
        edit(self.paths, ACCEPTANCE, '### Relations', '### 4 workers')
        self.assertTrue(s.check(refresh(self.paths)).ok)

    def test_procedure_needs_label_and_two_direct_actions(self):
        edit(self.paths, ACCEPTANCE, '**Procedure: demonstrate a stale revision**', '**Demonstration**')
        self.red_green("D18")
        self.paths = self.clean.copy()
        edit(self.paths, ACCEPTANCE, '2. **Complete another write.**', '- **Complete another write.**')
        edit(self.paths, ACCEPTANCE, '3. **Submit the prepared request.**', '- **Submit the prepared request.**')
        self.red_green("D18")

    def test_operator_questions_are_not_specification_procedures(self):
        edit(self.paths, SETTINGS, 'The fixture author must resolve the candidate capacity before adoption.', '### 1\\. Which option applies?\n\n1. **First choice.**\n2. Second choice.\n\n**Answer like so:**\n\n```text\n1. 1\n```')
        c = corpus(self.paths)
        diagnostics = s.Diagnostics()
        s.check_prose(c, c.markdown[SETTINGS], diagnostics)
        self.assertIn('D18', {d.code for d in diagnostics.errors})
        # Operator-facing question formatting does not apply inside specifications.
        self.assertIn('D32', self.codes())

    def test_warnings_do_not_fail_a_valid_structural_gate(self):
        extra = ' '.join(['word'] * 29) + '.\n\n' + ' '.join(['Short.'] * 7) + '\n\n42 is shown.\n'
        edit(self.paths, SETTINGS, 'The fixture author must resolve the candidate capacity before adoption.', 'The fixture author must resolve the candidate capacity before adoption.\n\n' + extra)
        c = refresh(self.paths)
        d = s.check(c)
        self.assertTrue(d.ok)
        self.assertTrue({'W01', 'W02'} <= {item.code for item in d.warnings})
        self.assertEqual(d.to_dict(), s.check(c).to_dict())

    def test_ambiguous_registered_phrase_warns_instead_of_guessing(self):
        metadata(self.paths, s.JSON_PATHS[0], lambda v: v['entities']['example.call-capacity']['forms'].append('commit capacity'))
        c = corpus(self.paths)
        diagnostics = s.check(c)
        self.assertTrue(diagnostics.ok, diagnostics.errors)
        self.assertIn('W04', {d.code for d in diagnostics.warnings})
        self.assertNotIn('D12', {d.code for d in diagnostics.errors})
        self.assertEqual(s.link_missing(c), {})
        edit(self.paths, SETTINGS, 'Commit capacity bounds', '[Commit capacity](#commit-capacity) bounds')
        diagnostics = s.check(refresh(self.paths))
        self.assertTrue(diagnostics.ok, diagnostics.errors)
        linked_line = self.paths[SETTINGS].decode().splitlines().index('[Commit capacity](#commit-capacity) bounds documents in one commit.') + 1
        self.assertFalse(any(d.code == 'W04' and d.path == SETTINGS and d.line == linked_line
                             for d in diagnostics.warnings))

    def test_ordinary_detail_prose_counts_but_attributed_quotation_does_not(self):
        long = ' '.join(['word'] * 29) + '.'
        edit(self.paths, SETTINGS, 'The fixture author must resolve the candidate capacity before adoption.', f'The fixture author must resolve the candidate capacity before adoption.\n\n> **Detail — explanation**\n>\n> {long}\n')
        c = refresh(self.paths)
        self.assertIn('W01', {d.code for d in s.check(c).warnings})
        quoted = self.clean.copy()
        edit(quoted, SETTINGS, 'The fixture author must resolve the candidate capacity before adoption.', f'The fixture author must resolve the candidate capacity before adoption.\n\n> {long}\n>\n> — A synthetic source\n')
        self.assertNotIn('W01', {d.code for d in s.check(refresh(quoted)).warnings})

    def test_blockquote_lazy_continuations_warn_with_source_lines_and_remedy(self):
        cases = (
            ('> **Detail — values**\n> First line.\nContinuation.\nAnother continuation.\n', [2, 3]),
            ('> A quotation.\nContinuation.\n> — Synthetic source\n', [1]),
            ('> > Nested quotation.\n> Nested continuation.\nOuter continuation.\n', [1, 2]),
            ('- > Quotation in a list.\n  Continuation.\n', [1]),
            ('> First line.\n> Continuation.\n>\n> Next paragraph.\n', []),
            ('> > Nested quotation.\n> > Continuation.\n', []),
            ('- > Quotation in a list.\n  > Continuation.\n', []),
            ('> Quotation.\n\nOrdinary paragraph.\n', []),
            ('> Quotation.\n\n    Literal text.\n', []),
            ('```markdown\n> Literal quotation.\nLiteral continuation.\n```\n', []),
            ('    > Literal quotation.\n    Literal continuation.\n', []),
            ('> ```text\n> Literal text.\n> ```\n', []),
        )
        for text, offsets in cases:
            with self.subTest(text=text):
                paths = self.clean.copy()
                paths[SETTINGS] += ('\n' + text).encode()
                first = len(paths[SETTINGS].decode().splitlines()) - len(text.splitlines()) + 1
                result = s.check(refresh(paths))
                warnings = [d for d in result.warnings if d.code == 'W07']
                self.assertTrue(result.ok, result.errors)
                self.assertEqual([(d.path, d.line) for d in warnings],
                                 [(SETTINGS, first + offset) for offset in offsets])
                self.assertTrue(all('prefix every line of the quote with >' in d.message for d in warnings))

    def test_sentence_counter_preserves_decimals_and_code_punctuation(self):
        tokens = s.MarkdownIt('commonmark').parse('Use 1.25 and `x. y! z?`. Next is 42. Done.')
        inline = next(t for t in tokens if t.type == 'inline')
        self.assertEqual(len(s.sentences(inline.children)), 3)

    def test_suspected_multi_action_and_long_cells_warn(self):
        edit(self.paths, ACCEPTANCE, '**Prepare a request.**', '**Read a request and then write its result.**')
        edit(self.paths, SETTINGS, 'bounds encoded bytes in one log group.', 'bounds encoded bytes in one log group.')
        edit(self.paths, SETTINGS, 'The fixture author must resolve the candidate capacity before adoption.', 'The fixture author must resolve the candidate capacity before adoption.\n\n| Name | Meaning |\n|---|---|\n| Example | ' + ' '.join(['word'] * 30) + ' |')
        c = refresh(self.paths)
        self.assertTrue(s.check(c).ok)
        self.assertIn('W05', {d.code for d in s.check(c).warnings})


class FactTests(CorpusFixture, unittest.TestCase):
    def test_fact_table_without_owner_names_line_and_repair(self):
        self.paths[ACCEPTANCE] += b'\n<a id="orphan"></a>\n## Orphan\n\n| Key | Value | Status | Basis |\n|---|---|---|---|\n| x | 1 | specified | [Fixture](settings.md#fixture-decision) |\n'
        errors = [d for d in self.codes_for('D04')]
        line = len(self.paths[ACCEPTANCE].splitlines())
        self.assertEqual(errors[0].message, f"fact table at line {line} is not inside a registered entity's home; move it under the owning entity's heading or register that entity")

    def test_fact_status_uses_contract_vocabulary(self):
        for status in ('later source note', 'inherited draft', 'conflicting source expression'):
            with self.subTest(status=status):
                self.paths = self.clean.copy()
                edit(self.paths, SETTINGS, '| specified |', f'| {status} |')
                errors = self.codes_for('D02')
                self.assertTrue(any('specified, provisional, observed, unresolved' in d.message for d in errors), errors)
        for status in ('specified', 'provisional', 'observed', 'unresolved'):
            self.paths = self.clean.copy()
            edit(self.paths, SETTINGS, '| specified |', f'| {status} |')
            self.assertNotIn('D02', self.codes())

    def test_prose_dates_do_not_claim_to_detect_fact_restatements(self):
        self.paths[SETTINGS] += b'\nRecorded on 2026-10-16 with 7 examples.\n'
        self.assertNotIn('W03', {d.code for d in s.check(refresh(self.paths)).warnings})

    def test_fact_anchor_belongs_inside_its_key_cell(self):
        edit(self.paths, SETTINGS, '<a id="log-group-limit-default"></a>default', 'default')
        self.red_green("D08")

    def test_two_anchors_in_one_fact_row_are_refused(self):
        edit(self.paths, SETTINGS, '<a id="log-group-limit-default"></a>default', '<a id="extra"></a><a id="log-group-limit-default"></a>default')
        self.red_green("D08")

    def test_literal_values_allow_grouping_and_markdown_formatting(self):
        for value in ("1024", "1_024", "1 024", "**1,024**", "`1024`"):
            paths = self.clean.copy()
            edit(paths, SETTINGS, 'Its provisional default borrows the [default]', f'Its provisional default borrows the [{value}]')
            self.assertTrue(s.check(refresh(paths)).ok, value)


    def test_descriptive_fact_labels_and_code_only_literals(self):
        for label in ('declared limit', 'borrowing limit', '**declared limit**', '`1024`', '``1024``'):
            paths = self.clean.copy()
            edit(paths, SETTINGS, 'Its provisional default borrows the [default]', f'Its provisional default borrows the [{label}]')
            self.assertTrue(s.check(refresh(paths)).ok, label)
        for label in ('`wrong`', '``wrong``', 'revision 2'):
            paths = self.clean.copy()
            edit(paths, SETTINGS, 'Its provisional default borrows the [default]', f'Its provisional default borrows the [{label}]')
            self.assertIn('D10', {d.code for d in s.check(corpus(paths)).errors}, label)


    def test_mismatched_literal_and_equivalent_measurement_are_refused(self):
        for label in ("2048", "1.024", "1024 documents"):
            self.paths = self.clean.copy()
            edit(self.paths, SETTINGS, 'Its provisional default borrows the [default]', f'Its provisional default borrows the [{label}]')
            self.red_green("D10")
        self.paths = self.clean.copy()
        edit(self.paths, ACCEPTANCE, 'Its [default](settings.md#log-group-limit-default)', 'Its [4194304 bytes](settings.md#log-group-limit-default)')
        self.red_green("D10")


    def test_arbitrary_literal_values_have_no_reserved_meanings(self):
        for literal in ('pending', 'required', 'null', 'a: b', '"Quoted"', '1.234,5', '[x, y]'):
            paths = self.clean.copy()
            edit(paths, SETTINGS, '| 4 MiB |', f'| {literal} |')
            self.assertTrue(s.check(refresh(paths)).ok, literal)
        self.assertNotEqual(s.normalize_literal('1.024', corpus(self.clean).contract), '1024')

    def test_generated_regions_cannot_supply_fact_homes(self):
        edit(self.paths, SETTINGS, '<a id="log-group-limit"></a>', s.START.format(document='example-demo') + '\n<a id="log-group-limit"></a>')
        self.paths[SETTINGS] += ('\n' + s.END + '\n').encode()
        self.red_green('D04')


class ContextSelectionTests(CorpusFixture, unittest.TestCase):
    def test_context_rewrites_only_links_to_included_destinations(self):
        self.paths[ACCEPTANCE] += b'\n> <div>\n> <a id="proof"></a>\n> Preserved evidence.\n> <a\n> id="proof-lines"></a>\n> </div>\n\n[Proof](#proof).\n'
        ctx = self.context()
        text = ctx.content.decode()
        self.assertIn('> <a id="pack-0-proof"></a>\n> Preserved evidence.', text)
        self.assertIn('[Proof](#pack-0-proof)', text)
        self.assertIn('> <a\n> id="pack-0-proof-lines"></a>', text)
        self.assertIn('[log group byte limit](#pack-1-log-group-limit)', text)
        self.assertIn('<a id="pack-1-log-group-limit"></a>', text)
        self.assertNotIn('](settings.md#log-group-limit)', text)
        self.assertIn('[writer](#pack-0-writer)', text)
        self.assertIn('<a id="writer"></a>', self.paths[ACCEPTANCE].decode())
        self.assertEqual(ctx.size_bytes, len(ctx.content))
        self.assertNotIn('</a></a>', text)


    def test_context_preserves_literal_links_and_handles_reference_links_and_base(self):
        self.paths[ACCEPTANCE] += b'\n[Writer reference][owner]\n\n[owner]: #writer "Owner"\n\n```markdown\n[writer](#writer)\n<a id="writer"></a>\n```\n\n[Writer](#writer) names the literal example.\n\n| Choice | Destination |\n|---|---|\n| Actor | [Writer \\| owner](#writer) |\n\n[Outside](https://example.invalid/x#writer)\n'
        c = refresh(self.paths)
        c.base = corpus(self.clean)
        ctx = s.select_context(c, {'version': 1, 'sections': ['example-demo#acceptance'],
                                  'required_test_reviews': ['example-demo#test-stale-revision']})
        text = ctx.content.decode()
        self.assertRegex(text, r'\[Writer reference\]\(#pack-\d+-writer "Owner"\)')
        self.assertIn('```markdown\n[writer](#writer)\n<a id="writer"></a>\n```', text)
        self.assertIn('[Outside](https://example.invalid/x#writer)', text)
        self.assertRegex(text, r'\[Writer \\\| owner\]\(#pack-\d+-writer\)')
        ids = re.findall(r'<a id="(pack-[^"<>]+)"></a>', text)
        self.assertEqual(len(ids), len(set(ids)))
        destinations = re.findall(r'\]\(#(pack-[^\s)]+)', text)
        self.assertTrue(set(destinations) <= set(ids))
        self.assertEqual(ctx.size_bytes, len(ctx.content))

    def test_context_keeps_links_to_source_outside_selected_ranges(self):
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0]['sections'][0].update(explanatory_dependencies=[]))
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0].pop('approval'))
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0].update(status='draft'))
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0]['sections'].append(dict(
            id='writer-only', path=ACCEPTANCE, anchor='writer', roles=[], summary='Explain the writer.',
            prerequisites=[], explanatory_dependencies=[])))
        edit(self.paths, ACCEPTANCE, 'It performs [acceptance](#acceptance) before allocating numbers.',
             'See [open questions](settings.md#open-questions) for unsettled work.')
        refresh(self.paths)
        ctx = self.context({'version': 1, 'sections': ['example-demo#writer-only']})
        self.assertIn('[open questions](settings.md#open-questions)', ctx.content.decode())

    def test_selected_test_expands_homes_and_declared_dependencies(self):
        # The narrow assigned section has no test-related names or dependencies.
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0]['sections'][0].update(explanatory_dependencies=[]))
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0]['sections'].append(dict(
            id='questions-only', path=SETTINGS, anchor='open-questions', roles=[],
            summary='Questions only.', prerequisites=[], explanatory_dependencies=[])))
        refresh(self.paths)
        ctx = self.context({'version': 1, 'sections': ['example-demo#questions-only'],
                            'required_test_reviews': ['example-demo#test-stale-revision']})
        self.assertIn('example.writer', ctx.manifest['included'])

    def test_selection_validates_each_corpus_only_once(self):
        c = corpus(self.paths)
        with patch.object(s, 'check', wraps=s.check) as checker:
            s.select_context(c, {'version': 1, 'sections': ['example-demo#acceptance']})
        self.assertEqual(checker.call_count, 1)

    def test_context_sources_follow_manifest_order_then_source_order(self):
        # Reverse lexical path order without changing the document's reading order.
        paths = {p.replace('acceptance.md', 'z.md').replace('settings.md', 'a.md'):
                 b.replace(b'acceptance.md', b'z.md').replace(b'settings.md', b'a.md')
                 for p, b in self.clean.items()}
        edit(paths, 'docs/example/z.md', '# Acceptance', '# Z')
        edit(paths, 'docs/example/a.md', '# Settings', '# A')
        refresh(paths)
        result = self.context(paths=paths)
        sources = result.manifest['ranges']
        self.assertEqual([item['path'] for item in sources], ['docs/example/z.md', 'docs/example/a.md'])

    def test_context_contains_entire_registry_exact_bytes_and_unique_ranges(self):
        ctx = self.context()
        self.assertEqual(ctx.size_bytes, len(ctx.content))
        self.assertEqual(ctx.manifest['size_bytes'], len(ctx.content))
        self.assertIn(b'example.call-capacity', ctx.content)
        ranges = ctx.manifest['ranges']
        for a, b in zip(ranges, ranges[1:]):
            self.assertTrue(a['path'] != b['path'] or a['end'] < b['start'])
        self.assertIn('complete-registry', ctx.manifest['included'])

    def test_context_rejects_unknown_selector_and_missing_scope(self):
        self.context_error('D06', {'version': 1, 'sections': ['example-demo#missing']})
        self.context_error('D02', {'version': 1, 'sections': []})

    def test_context_dependencies_expand_transitively_and_deduplicate_cycles(self):
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0]['sections'][1]['explanatory_dependencies'].append({'section': 'example-demo#acceptance', 'reason': 'Demonstrate a cycle.'}))
        refresh(self.paths)
        ctx = self.context()
        self.assertIn('example-demo#settings', ctx.manifest['included'])
        self.assertEqual(len(ctx.manifest['ranges']), 2)

    def test_ordinary_links_in_added_home_do_not_expand_context(self):
        # Narrow the assigned range to Writer. Its home links Acceptance, which is
        # registered but must not join source context merely because it is linked.
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0]['sections'].append(dict(id='writer-only', path=ACCEPTANCE, anchor='writer', roles=[], summary='Writer alone.', prerequisites=[], explanatory_dependencies=[])))
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0]['sections'][0].update(explanatory_dependencies=[]))
        refresh(self.paths)
        ctx = self.context({'version': 1, 'sections': ['example-demo#writer-only']})
        self.assertIn('example.acceptance', ctx.manifest['inclusion_reasons'])
        self.assertIn('example.writer', ctx.manifest['included'])
        # The selected writer section actually uses Acceptance, so its home belongs.
        # A second ordinary link in that added home (the byte-policy setting) does not.
        self.assertNotIn('example.log-group-limit', ctx.manifest['inclusion_reasons'])

    def test_context_refuses_omission_stale_baseline_budget_and_missing_review_coverage(self):
        assignment = {'version': 1, 'sections': ['example-demo#acceptance']}
        self.context_error('D24', dict(assignment, baseline='wrong'))
        self.context_error('D25', dict(assignment, budget_bytes=1))
        self.context_error('D26', dict(assignment, review_plan=[{'responsibilities': ['technical']}]))

    def test_assignment_rejects_removed_documentation_budget_alias(self):
        self.context_error('D02', {'version': 1, 'sections': ['example-demo#acceptance'], 'available_bytes': 100})

    def test_assignment_rejects_removed_caller_pack_inventory(self):
        assignment = {'version': 1, 'sections': ['example-demo#acceptance']}
        ctx = self.context(assignment)
        pack = dict(baseline=ctx.manifest['baseline'], registry_digest=ctx.manifest['registry_digest'], included=[])
        self.context_error('D02', dict(assignment, pack=pack))

    def test_changed_sections_compare_source_subtrees_without_line_number_noise(self):
        base = corpus(self.paths)
        self.paths[ACCEPTANCE] = b'Unregistered preamble.\n\n' + self.paths[ACCEPTANCE]
        self.assertEqual(s.changed_sections(base, corpus(self.paths)), [])
        edit(self.paths, ACCEPTANCE, '**Result:** Return', '**Result:** Report')
        self.assertEqual(s.changed_sections(base, corpus(self.paths)), ['example-demo#acceptance'])
        metadata(self.paths, 'docs/DOCUMENTS.json', lambda value: value['documents'][0]['sections'].append(
            dict(id='writer-only', path=ACCEPTANCE, anchor='writer', roles=['mechanism'],
                 summary='Process writes.', prerequisites=[], explanatory_dependencies=[])))
        self.assertEqual(s.changed_sections(base, corpus(self.paths)),
                         ['example-demo#acceptance', 'example-demo#writer-only'])

    def test_changed_fact_and_qualification_select_unchanged_linked_tests(self):
        base = corpus(self.paths)
        # The requirement explicitly references its canonical fact.
        edit(self.paths, ACCEPTANCE, '**Condition:** A request', '**Condition:** The [default](settings.md#commit-capacity-default) applies. A request')
        base = refresh(self.paths)
        for before, after in (('| 1,024 |', '| 2,048 |'), ('| 1,024 | provisional', '| 1,024 | specified'), ('Qualify the selected capacity', 'Inspect the selected capacity')):
            changed = self.paths.copy()
            edit(changed, SETTINGS, before, after)
            report = s.requirement_changes(base, corpus(changed))
            self.assertEqual(report.changes[0]['tests'], ['example-demo#test-stale-revision'])
            self.assertEqual(report.changes[0]['changed_facts'][0]['id'], 'example.commit-capacity#default')

    def test_changed_requirement_requires_test_review_input(self):
        base = corpus(self.paths)
        edit(self.paths, ACCEPTANCE, '**Result:** Return `Conflict`', '**Result:** Report `Conflict`')
        candidate = corpus(self.paths)
        self.assertIn('D31', {d.code for d in s.check(candidate, base).errors})
        candidate.assignment = {'required_test_reviews': ['example-demo#test-stale-revision']}
        self.assertNotIn('D31', {d.code for d in s.check(candidate, base).errors})

    def test_removed_requirement_requires_resolving_decision(self):
        base = corpus(self.paths)
        edit(self.paths, ACCEPTANCE, '### Requirement: stale-revision', '### Former stale-revision')
        candidate = corpus(self.paths)
        self.assertIn('D22', {d.code for d in s.check(candidate, base).errors})
        candidate.assignment = {'removal_decisions': {'example-demo#req-stale-revision': 'example-demo#fixture-decision'}, 'required_test_reviews': ['example-demo#test-stale-revision']}
        self.assertNotIn('D22', {d.code for d in s.check(candidate, base).errors})

    def test_context_review_plan_is_checked_without_spawning_reviewers(self):
        assignment = {'version': 1, 'sections': ['example-demo#acceptance'], 'review_plan': []}
        with self.assertRaises(s.SpecDocsError) as caught:
            self.context(assignment)
        errors = caught.exception.diagnostics.errors
        self.assertEqual(len([d for d in errors if d.code == 'D26']), 5)

    def test_context_applies_whole_scenario_and_changed_test_selectors(self):
        ctx = self.context({'version': 1, 'sections': ['example-demo#settings'], 'scenarios': ['example-demo#stale-revision'], 'required_test_reviews': ['example-demo#test-stale-revision'], 'label': 'candidate'})
        self.assertIn('example-demo#acceptance', ctx.manifest['included'])
        self.assertIn('example-demo#test-stale-revision', ctx.manifest['included'])
        self.assertEqual(ctx.manifest['label'], 'candidate')

    def test_change_review_context_contains_base_tests_and_changed_declarations(self):
        base = corpus(self.paths)
        edit(self.paths, ACCEPTANCE, '**Result:** Return `Conflict`', '**Result:** Report `Conflict`')
        candidate = refresh(self.paths)
        candidate.base = base
        assignment = {'version': 1, 'sections': ['example-demo#settings'], 'required_test_reviews': ['example-demo#test-stale-revision']}
        ctx = s.select_context(candidate, assignment)
        self.assertIn('base:example-demo#test-stale-revision', ctx.manifest['included'])
        self.assertIn('base:example.writer', ctx.manifest['included'])
        self.assertIn('example.writer', ctx.manifest['included'])
        self.assertIn(b'**Result:** Return `Conflict`', ctx.content)
        self.assertIn(b'**Result:** Report `Conflict`', ctx.content)
        self.assertIn('base_provenance', ctx.manifest)
        self.assertEqual(ctx.size_bytes, len(ctx.content))

    def test_malformed_context_fields_produce_diagnostics(self):
        for key, value in [('removal_decisions', []), ('removal_decisions', {'x': 1}), ('label', []), ('budget_bytes', True), ('review_plan', [{'responsibilities': [1]}]), ('pack', 0)]:
            assignment = {'version': 1, 'sections': ['example-demo#acceptance'], key: value}
            self.context_error('D02', assignment)


class NavigationTests(CorpusFixture, unittest.TestCase):
    def test_repetition_ignores_generated_regions_literals_and_attributed_quotes(self):
        sentence = 'The displayed capacity comes from the single declared batch value.'
        self.paths[SETTINGS] += ('\n' + sentence + '\n\n```text\n' + sentence + '\n' + sentence +
                                 '\n```\n\n> ' + sentence + '\n>\n> — Example author\n').encode()
        self.assertNotIn('D35', self.codes())
        refresh(self.paths)
        self.assertTrue(s.check(corpus(self.paths)).ok)

    def test_entity_index_uses_definition_sentence_without_following_purpose(self):
        edit(self.paths, SETTINGS, 'Commit capacity bounds documents in one commit.',
             'Commit capacity is the maximum document count in one commit.\nIt prevents oversized submissions.')
        output = s.generate_navigation(corpus(self.paths))['docs/generated/example-demo.md'].decode()
        self.assertIn('Commit capacity is the maximum document count in one commit.', output)
        self.assertNotIn('It prevents oversized submissions.', output)

    def test_map_places_diagram_before_generated_overview(self):
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0].update(navigation={'path': ACCEPTANCE, 'region': 'example-demo'}))
        self.paths.pop('docs/generated/example-demo.md')
        edit(self.paths, ACCEPTANCE, 'This tour follows a refusal before explaining its limits.',
             'This tour follows a refusal before explaining its limits.\n\nWhat does the tool check?\n\n```mermaid\nflowchart TD\n    A[Source] --> B[Check]\n```')
        self.paths[ACCEPTANCE] += ('\n' + s.START.format(document='example-demo') + '\n' + s.END + '\n').encode()
        c = refresh(self.paths)
        text = self.paths[ACCEPTANCE].decode()
        self.assertLess(text.index('```mermaid'), text.index('## Overview'))
        self.assertTrue(s.check(c).ok)

    def test_navigation_keeps_complete_introduction_together(self):
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0].update(
            navigation={'path': ACCEPTANCE, 'region': 'example-demo'}))
        self.paths.pop('docs/generated/example-demo.md')
        original = 'This tour follows a refusal before explaining its limits.'
        for diagram in ('', '\n\nWhat does the tool check?\n\n```mermaid\nflowchart TD\n    A[Source] --> B[Check]\n```'):
            with self.subTest(diagram=bool(diagram)):
                paths = self.paths.copy()
                edit(paths, ACCEPTANCE, original,
                     original + diagram + '\n\nRead these prerequisites before the tour.')
                paths[ACCEPTANCE] += ('\n' + s.START.format(document='example-demo') + '\n' + s.END + '\n').encode()
                refresh(paths)
                text = paths[ACCEPTANCE].decode()
                self.assertLess(text.index('Read these prerequisites'), text.index('## Overview'))
                self.assertEqual(s.generate_navigation(corpus(paths))[ACCEPTANCE], paths[ACCEPTANCE])
                self.assertTrue(s.check(corpus(paths)).ok)

    def test_navigation_region_follows_introduction_before_first_subheading(self):
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0].update(navigation={'path': ACCEPTANCE, 'region': 'example-demo'}))
        del self.paths['docs/generated/example-demo.md']
        self.paths[ACCEPTANCE] += ('\n' + s.START.format(document='example-demo') + '\nold\n' + s.END + '\n').encode()
        c = refresh(self.paths)
        text = self.paths[ACCEPTANCE].decode()
        self.assertLess(text.index('**Procedure:'), text.index(s.START.format(document='example-demo')))
        self.assertLess(text.index(s.END), text.index('<a id="writer"></a>'))
        self.assertEqual(text.splitlines().count('# Acceptance'), 1)
        self.assertFalse(text.endswith('\n\n'))
        self.assertTrue(s.check(c).ok)

    def test_navigation_lists_second_level_sections(self):
        output = self.paths['docs/generated/example-demo.md'].decode()
        self.assertIn('[Writer](../example/acceptance.md#writer)', output.split('## Entity index')[0])
        self.assertIn('Use this map to choose the next explanation to read.', output)
        self.assertIn('Each technical term below links to its defining Markdown section.', output)

    def test_miniature_retains_multirow_table_and_complete_registry(self):
        c = corpus(self.paths)
        self.assertTrue(s.check(c).ok)
        self.assertEqual(len(c.entities), 5)
        self.assertEqual(len(c.facts), 3)
        self.assertEqual(c.facts["example.log-group-limit#default"]["value"], "4 MiB")
        self.assertEqual(c.facts["example.log-group-limit#scope"]["value"], "instance")

    def test_generated_navigation_and_attributes_are_freshness_checked(self):
        self.paths["docs/generated/example-demo.md"] += b"Manual edit\n"
        self.red_green("D17")
        self.assertTrue(s.check(refresh(self.paths)).ok)
        self.assertIn(b'linguist-generated=true', self.paths['.gitattributes'])
        self.assertEqual(s.generate_navigation(corpus(self.paths)), s.generate_navigation(corpus(self.paths)))

    def test_single_file_navigation_region_preserves_authored_source(self):
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0].update(navigation={'path': ACCEPTANCE, 'region': 'example-demo'}))
        del self.paths['docs/generated/example-demo.md']
        self.paths[ACCEPTANCE] += ('\n' + s.START.format(document='example-demo') + '\nold\n' + s.END + '\n').encode()
        c = refresh(self.paths)
        self.assertTrue(s.check(c).ok)
        self.assertIn(b'## Writer', self.paths[ACCEPTANCE])
        self.assertEqual(len(c.facts), 3)



if __name__ == "__main__":
    unittest.main()
