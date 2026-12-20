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


class CorpusTests(CorpusFixture, unittest.TestCase):
    def test_predecessor_only_prerequisites_warn_above_five_sections(self):
        def extend(v):
            doc = v['documents'][0]
            for i in range(4):
                previous = doc['sections'][-1]['id']
                doc['sections'].append(dict(id=f'extra-{i}', path=SETTINGS, anchor=f'extra-{i}',
                    roles=[], summary=f'Explain case {i} and its result.',
                    prerequisites=['example-demo#' + previous], explanatory_dependencies=[]))
        metadata(self.paths, s.JSON_PATHS[1], extend)
        for i in range(4):
            self.paths[SETTINGS] += f'\n<a id="extra-{i}"></a>\n## Extra {i}\n\nCase {i} returns its result.\n'.encode()
        self.assertIn('W06', {d.code for d in s.check(corpus(self.paths)).warnings})
        self.assertTrue(s.check(refresh(self.paths)).ok)
        six_sections = self.paths[s.JSON_PATHS[1]]
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0]['sections'].pop())
        self.assertNotIn('W06', {d.code for d in s.check(corpus(self.paths)).warnings})
        self.paths[s.JSON_PATHS[1]] = six_sections
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0]['sections'][-1].update(prerequisites=[]))
        self.assertNotIn('W06', {d.code for d in s.check(corpus(self.paths)).warnings})

    def test_executable_method_requires_implementation_and_other_methods_require_evidence(self):
        edit(self.paths, ACCEPTANCE, '**Method:** analysis.', '**Method:** test.')
        self.assertIn('D02', self.codes())
        self.paths['tests/example.py'] = b'import unittest\nclass Suite(unittest.TestCase):\n    def test_ok(self): pass\n'
        self.implementation('[tests/example.py::Suite::test_ok](../../tests/example.py)')
        self.assertTrue(s.check(refresh(self.paths)).ok)
        edit(self.paths, ACCEPTANCE, '**Method:** test.', '**Method:** analysis.')
        self.assertIn('D02', self.codes())
        self.paths[ACCEPTANCE] = self.paths[ACCEPTANCE].split(b'\n**Implementation:**')[0]
        self.assertTrue(s.check(refresh(self.paths)).ok)

    def test_repeated_example_annotations_are_not_duplicate_declaration_fields(self):
        self.paths[SETTINGS] += b'\n```text\nwriter\n```\n\n**Entities in this example:** [Writer](acceptance.md#writer).\n\n```text\nwriter\n```\n\n**Entities in this example:** [Writer](acceptance.md#writer).\n'
        self.assertTrue(s.check(refresh(self.paths)).ok)

    def test_repository_without_writing_rules_uses_the_tool_profile(self):
        self.paths.pop(s.PROFILE_PATH, None)
        self.assertTrue(s.check(refresh(self.paths)).ok)
        self.assertEqual(corpus(self.paths).profile['name'], 'house-technical-english')

    def test_tracked_markdown_requires_classification(self):
        self.paths["docs/forgotten.md"] = b"# Forgotten\n"
        self.red_green("D01")

    def test_duplicate_json_keys_are_not_last_value_wins(self):
        edit(self.paths, s.JSON_PATHS[0], '"version": 1', '"version": 1, "version": 1')
        self.red_green("D02")

    def test_unknown_fields_and_versions_are_refused(self):
        for mutate in (lambda v: v.update(version=2), lambda v: v["entities"]["example.writer"].update(unknown=True)):
            self.paths = self.clean.copy()
            metadata(self.paths, s.JSON_PATHS[0], mutate)
            self.red_green("D02")

    def test_duplicate_section_identity_has_source(self):
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v["documents"][0]["sections"].append(v["documents"][0]["sections"][0].copy()))
        self.red_green("D03")

    def test_home_needs_heading_anchor_and_introductory_meaning(self):
        edit(self.paths, ACCEPTANCE, 'The writer processes write requests.', '')
        edit(self.paths, ACCEPTANCE, 'It performs [acceptance](#acceptance) before allocating numbers.', '')
        self.red_green("D04")

    def test_name_attribute_does_not_replace_explicit_id(self):
        edit(self.paths, ACCEPTANCE, '<a id="writer"></a>', '<a name="writer"></a>')
        self.red_green("D02")

    def test_duplicate_anchor_is_not_a_unique_home(self):
        edit(self.paths, ACCEPTANCE, '<a id="writer"></a>', '<a id="writer"></a>\n<a id="writer"></a>')
        self.assertIn("D03", self.codes())
        self.red_green("D04")

    def test_path_escape_in_input_is_refused(self):
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v["inventory"].append({"path": "../escape.md", "kind": "specification"}))
        self.red_green("D02")

    def test_invalid_utf8_is_not_silently_skipped(self):
        self.paths[SETTINGS] += b"\xff"
        self.red_green("D05")

    def test_local_fragment_must_be_explicit_and_present(self):
        edit(self.paths, ACCEPTANCE, '(#writer)', '(#missing-writer)')
        self.red_green("D06")

    def test_external_url_syntax_is_checked_without_network(self):
        edit(self.paths, ACCEPTANCE, '(#writer)', '(https://)')
        self.red_green("D06")

    def test_entity_scope_cannot_omit_its_own_document(self):
        metadata(self.paths, s.JSON_PATHS[0], lambda v: v["entities"]["example.writer"].update(scope=[]))
        self.red_green("D07")

    def test_runner_declarations_validate_commands_and_patterns(self):
        valid = dict(pattern='tests/*.spec', kind='junit',
                     testcase=dict(classname='{file}', name='{selector}'),
                     batch=['runner', '{report}', '{selectors}'], reports=['reports/*.xml'])
        for invalid in (None, {}, [None], [dict(valid, pattern='../*.spec')],
                        [dict(valid, command=['old-runner'])], [dict(valid, kind='unknown')],
                        [dict(valid, reports=[])], [dict(valid, reports=['../*.xml'])],
                        [dict(valid, testcase={})], [dict(valid, testcase=dict(name='{unknown}'))],
                        [dict(valid, testcase=dict(unknown='{file}::{selector}'))],
                        [dict(valid, batch=[])], [dict(valid, batch=['runner', '{report}'])],
                        [dict(valid, batch=['runner', '{report}', 'prefix{selectors}'])],
                        [dict(valid, batch=['runner', '{report}', '{selectors}', '{unknown}'])],
                        [dict(valid, kind='unittest')], [valid, valid]):
            paths = self.clean.copy()
            metadata(paths, s.JSON_PATHS[1], lambda value: value.update(test_runners=invalid))
            self.assertIn('D02', {item.code for item in s.check(corpus(paths)).errors})
        for runner in (valid, dict(pattern='*.py', kind='unittest', reports=['reports/python.xml'])):
            metadata(self.paths, s.JSON_PATHS[1], lambda value: value.update(test_runners=[runner]))
            self.assertTrue(s.check(refresh(self.paths)).ok)

    def test_heading_text_still_refuses_rejected_names(self):
        edit(self.paths, ACCEPTANCE, '### Relations', '### Acceptance gate')
        self.red_green('D13')

    def test_rejected_forms_are_diagnosed(self):
        edit(self.paths, ACCEPTANCE, 'defines the refusal.', 'defines the acceptance gate.')
        self.red_green("D13")

    def test_rejected_form_is_diagnosed_when_the_text_holds_all_its_runs(self):
        # Each rejected form is searched only in a text that holds every one of its ASCII runs.
        metadata(self.paths, s.JSON_PATHS[0], lambda v: v["entities"]["example.writer"]["rejected_forms"].extend(
            dict(text=text, replacement="writer", reason="Fixture.") for text in ("kit maker", "set up", "naïve")))
        accepted = self.paths.copy()
        refresh(accepted)
        texts = {"two runs": "the kit maker", "folded case": "the \u017fET UP", "no ASCII run": "a naïve one"}
        for label, text in texts.items():
            with self.subTest(label):
                paths = accepted.copy()
                paths[ACCEPTANCE] += f"\nNote {text}.\n".encode()
                diagnosed = [d.message for d in s.check(corpus(paths)).errors if d.code == "D13"]
                self.assertEqual(diagnosed, ["rejected form for entity 'example.writer'; use its registered replacement"])
        accepted[ACCEPTANCE] += b"\nNote the maker kit and the kit's maker.\n"
        self.assertTrue((result := s.check(refresh(accepted))).ok, result.errors)

    def test_case_sensitive_rejected_form_keeps_corrected_spelling_accepted(self):
        edit(self.paths, SETTINGS, "bounds encoded bytes in one log group.",
             "bounds encoded bytes in one log group; its code spelling is `log_group_max_bytes`.")
        metadata(self.paths, s.JSON_PATHS[0], lambda v: v["entities"]["example.log-group-limit"]["rejected_forms"].append(
            dict(text="LOG_GROUP_MAX_BYTES", replacement="log_group_max_bytes", reason="Settings are lower snake case.")))
        self.assertIn("D13", self.codes(), "a rejected form matches without regard to case by default")
        metadata(self.paths, s.JSON_PATHS[0], lambda v: v["entities"]["example.log-group-limit"]["rejected_forms"][-1].update(
            case_sensitive=True))
        self.assertTrue((result := s.check(refresh(self.paths))).ok, result.errors)
        edit(self.paths, SETTINGS, "its code spelling is `log_group_max_bytes`.",
             "its code spelling is `LOG_GROUP_MAX_BYTES`.")
        self.assertIn("D13", self.codes())

    def test_rejected_form_case_sensitivity_must_be_boolean(self):
        metadata(self.paths, s.JSON_PATHS[0], lambda v: v["entities"]["example.acceptance"]["rejected_forms"][0].update(
            case_sensitive="yes"))
        self.red_green("D02")

    def test_structured_symbols_obey_compiled_naming_rule(self):
        metadata(self.paths, s.JSON_PATHS[0], lambda v: v["entities"]["example.call-capacity"].update(symbols=["BadName"]))
        self.red_green("D14")

    def test_malformed_naming_patterns_are_input_errors(self):
        metadata(self.paths, s.JSON_PATHS[0], lambda v: v["naming_rules"][0].update(pattern="["))
        self.red_green("D02")

    def test_one_generalist_can_cover_all_review_responsibilities(self):
        ctx = self.context({'version': 1, 'sections': ['example-demo#acceptance'], 'review_plan': [{'id': 'generalist', 'responsibilities': corpus(self.paths).contract['review_responsibilities']}]})
        self.assertGreater(ctx.size_bytes, 0)

    def test_unknown_table_columns_are_not_silently_ignored(self):
        edit(self.paths, SETTINGS, '| Key | Value | Status | Basis |', '| Key | Value | Status | Unknown |')
        self.red_green('D02')

    def test_implementation_accepts_framework_names_with_spaces(self):
        self.paths['tests/example.py'] = b'# synthetic test source\n'
        self.implementation('[tests/example.py::batch > accepts full name](../../tests/example.py)')
        self.assertTrue(s.check(refresh(self.paths)).ok)

    def test_declared_dependency_requires_reason_and_known_section(self):
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0]['sections'][0]['explanatory_dependencies'][0].update(reason=''))
        self.red_green('D02')
        self.paths = self.clean.copy()
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v['documents'][0]['sections'][0]['explanatory_dependencies'][0].update(section='example-demo#absent'))
        self.red_green('D06')

    def test_absent_profile_is_not_replaced_by_local_limits(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = Path(directory) / 'writing.md'
            profile.write_text('# No machine-readable profile\n')
            with patch.object(s, 'PROFILE', profile):
                self.assertIn('D02', self.codes())
        self.assertTrue(s.check(corpus(self.paths)).ok)

    def test_runtime_and_dependency_mismatch_stop_without_a_fallback_parser(self):
        with patch('spec_docs.importlib.metadata.version', return_value='0.0'):
            with self.assertRaises(s.SpecDocsError) as caught:
                s.validate_runtime()
            self.assertEqual(caught.exception.exit_code, 2)
        s.validate_runtime()

    def test_declared_source_is_parsed_once_and_reused_by_all_operations(self):
        with patch('spec_docs.parse_markdown', wraps=s.parse_markdown) as parser:
            c = corpus(self.paths)
            s.check(c)
            s.generate_navigation(c)
            s.select_context(c, {'version': 1, 'sections': ['example-demo#acceptance']})
            paths = [call.args[0] for call in parser.call_args_list]
            self.assertEqual(paths.count(ACCEPTANCE), 1)
            self.assertEqual(paths.count(SETTINGS), 1)

    def test_reading_order_places_tour_before_mechanisms(self):
        def wrong_order(manifest):
            manifest['documents'][0]['sections'][0]['roles'].remove('tour')
            manifest['documents'][0]['sections'][1]['roles'].append('tour')
        metadata(self.paths, s.JSON_PATHS[1], wrong_order)
        self.red_green('D15')


    def test_link_refuses_intersecting_first_use_edits(self):
        metadata(self.paths, 'docs/ENTITIES.json', lambda value: (
            value['entities']['example.writer'].update(forms=['prepared write']),
            value['entities']['example.acceptance'].update(forms=['write request'])))
        self.paths[ACCEPTANCE] += b'\n<a id="overlap"></a>\n## Overlap\n\nA prepared write request arrives.\n'
        with self.assertRaisesRegex(s.SpecDocsError, 'intersecting.*rewrite'):
            s.link_missing(corpus(self.paths))


    def test_implementation_uses_collected_field_outside_detail_examples(self):
        self.paths['tests/example.py'] = b'# synthetic test file\n'
        edit(self.paths, ACCEPTANCE, '**Method:** analysis.', '**Method:** test.')
        edit(self.paths, ACCEPTANCE, '**Expected:** `Conflict`, unchanged allocation state and no appended write.',
             '> **Detail — invalid field example**\n>\n> **Implementation:** invalid example.\n\n'
             '**Expected:** `Conflict`, unchanged allocation state and no appended write.\n\n'
             '**Implementation:** [tests/example.py::Suite::test_case](../../tests/example.py)')
        self.assertTrue(s.check(corpus(self.paths)).ok, s.check(corpus(self.paths)).errors)


    def test_fact_basis_evidence_changes_select_tests_from_both_snapshots(self):
        edit(self.paths, ACCEPTANCE, '**Result:** Return', '**Result:** Apply [capacity](settings.md#commit-capacity-default) and return')
        base = corpus(self.paths)
        edit(self.paths, SETTINGS, 'The fixture author must resolve the candidate capacity before adoption.',
             'The fixture author must resolve the candidate capacity after measurement.')
        candidate = corpus(self.paths)
        changes = s.requirement_changes(base, candidate).changes
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]['tests'], ['example-demo#test-stale-revision'])
        self.assertEqual(changes[0]['changed_facts'][0]['id'], 'example.commit-capacity#default')
        self.assertIn('after measurement', changes[0]['changed_facts'][0]['candidate']['evidence'][0]['text'])
        self.assertIn('before adoption', changes[0]['changed_facts'][0]['base']['evidence'][0]['text'])
        # Unrelated sections do not become recursive evidence dependencies.
        self.paths = self.clean.copy()
        self.assertEqual(s.requirement_changes(base, base).changes, [])


    def test_fact_evidence_in_preserved_markdown_uses_captured_section(self):
        self.paths['docs/evidence.md'] = b'<a id="proof"></a>\n## Proof\n\nSequential submissions only.\n\n<a id="unrelated"></a>\n## Other evidence\n\nUnrelated evidence.\n'
        metadata(self.paths, 'docs/DOCUMENTS.json', lambda value: value['inventory'].append(
            dict(path='docs/evidence.md', kind='evidence')))
        edit(self.paths, SETTINGS, '[Capacity qualification](#open-questions)', '[Capacity qualification](../evidence.md#proof)')
        edit(self.paths, ACCEPTANCE, '**Result:** Return', '**Result:** Apply [capacity](settings.md#commit-capacity-default) and return')
        base = corpus(self.paths)
        edit(self.paths, 'docs/evidence.md', 'Unrelated evidence.', 'An unrelated revision.')
        self.assertEqual(s.requirement_changes(base, corpus(self.paths)).changes, [])
        edit(self.paths, 'docs/evidence.md', 'Sequential submissions only.', 'Sequential or concurrent submissions.')
        changes = s.requirement_changes(base, corpus(self.paths)).changes
        self.assertEqual(changes[0]['tests'], ['example-demo#test-stale-revision'])
        self.assertIn('Sequential or concurrent', changes[0]['changed_facts'][0]['candidate']['evidence'][0]['text'])


    def test_navigation_ignores_literal_marker_examples(self):
        metadata(self.paths, 'docs/DOCUMENTS.json', lambda value: value['documents'][0].update(
            navigation={'path': ACCEPTANCE, 'region': 'example-demo'}))
        del self.paths['docs/generated/example-demo.md']
        marker = s.START.format(document='example-demo')
        example = f'\n```markdown\n{marker}\nliteral example\n{s.END}\n```\n'
        self.paths[ACCEPTANCE] += (example + f'\n{marker}\nold\n{s.END}\n').encode()
        c = refresh(self.paths)
        self.assertTrue(s.check(c).ok, s.check(c).errors)
        self.assertIn(example.encode(), self.paths[ACCEPTANCE])
        self.assertEqual(s.generate_navigation(c)[ACCEPTANCE], self.paths[ACCEPTANCE])


    def test_generated_navigation_encodes_paths_and_fragments(self):
        fixture = Path(__file__).parent / 'fixtures/minimal'
        self.paths = {p.relative_to(fixture).as_posix(): p.read_bytes() for p in fixture.rglob('*') if p.is_file()}
        new = 'docs/example guide.md'
        self.paths[new] = self.paths.pop('docs/example.md')
        for path in ('docs/DOCUMENTS.json', 'docs/ENTITIES.json'):
            self.paths[path] = self.paths[path].replace(b'example.md', b'example guide.md')
        self.paths[new] = self.paths[new].replace(b'example.md#', b'example%20guide.md#')
        c = refresh(self.paths)
        self.assertIn(b'example%20guide.md#', self.paths[new])
        self.assertTrue(s.check(c).ok, s.check(c).errors)
        self.assertEqual(s.relative_link('docs/nav.md', 'docs/a b.md', 'a b'), 'a%20b.md#a%20b')


    def test_navigation_escapes_visible_labels_in_every_entry(self):
        title = 'Files [local] C:\\'
        edit(self.paths, ACCEPTANCE, '\n# Acceptance\n', '\n# `Files [local] C:\\`\n')
        edit(self.paths, ACCEPTANCE, '\n## Writer\n', '\n## `Files [local] C:\\`\n')
        c = corpus(self.paths)
        # Exercise the entity label independently from its naming contract.
        c.entities['example.writer']['title'] = title
        output = s.project_navigation(c)['docs/generated/example-demo.md'].decode()
        md = s.parse_markdown('docs/generated/example-demo.md', output, s.Diagnostics())
        links = [link for link in md.links if link.label == title]
        self.assertEqual(len(links), 4)  # section, nested heading, prerequisite, entity
        self.assertEqual({link.target.split('#')[-1] for link in links}, {'acceptance-section', 'writer'})


    def test_procedure_requires_each_direct_action_to_open_bold(self):
        self.paths[ACCEPTANCE] += b'\n**Procedure: inspect results**\n\n1. Read the result.\n2. **Check the state.** It remains intact.\n'
        errors = s.check(corpus(self.paths)).errors
        self.assertTrue(any(d.code == 'D18' and 'bold action' in d.message for d in errors), errors)
        edit(self.paths, ACCEPTANCE, '1. Read the result.', '1. **Read the result.**')
        self.assertTrue(s.check(corpus(self.paths)).ok)


    def test_link_repair_preserves_markdown_sensitive_visible_names(self):
        metadata(self.paths, s.JSON_PATHS[0], lambda value:
                 value['entities']['example.writer']['forms'].append('C:\\'))
        self.paths[ACCEPTANCE] += b'\n<a id="path-use"></a>\n## Path use\n\nUse C:\\ here.\n'
        before = corpus(self.paths)
        self.assertIn('D12', {d.code for d in s.check(before).errors})
        self.paths.update(s.link_missing(before))
        after = corpus(self.paths)
        self.assertEqual([s.visible(t.children) for t in before.markdown[ACCEPTANCE].tokens if t.type == 'inline'],
                         [s.visible(t.children) for t in after.markdown[ACCEPTANCE].tokens if t.type == 'inline'])
        self.assertEqual([(link.label, link.target) for link in after.markdown[ACCEPTANCE].links
                          if link.label == 'C:\\'], [('C:\\', '#writer')])
        self.assertTrue(s.check(refresh(self.paths)).ok)
        self.assertEqual(s.link_missing(after), {})


    def test_context_rewrites_html_encoded_anchors_with_attribute_escaping(self):
        for prefix in ('', '> '):
            with self.subTest(container=bool(prefix)):
                self.paths = self.clean.copy()
                self.paths[ACCEPTANCE] += (
                    '\n' + prefix + '<div>\n' + prefix + '<a id="limits&amp;bounds&quot;quoted"></a>\n'
                    + prefix + '</div>\n\n[Limits](#limits%26bounds%22quoted)\n'
                    + '\nInline <a id="inline&amp;bounds&quot;quoted"></a> anchor.\n\n'
                    + '[Inline](#inline%26bounds%22quoted)\n').encode()
                text = self.context().content.decode()
                self.assertIn(prefix + '<a id="pack-0-limits&amp;bounds&quot;quoted"></a>', text)
                self.assertIn('[Limits](#pack-0-limits%26bounds%22quoted)', text)
                self.assertIn('<a id="pack-0-inline&amp;bounds&quot;quoted"></a>', text)
                self.assertIn('[Inline](#pack-0-inline%26bounds%22quoted)', text)


    def test_diagnostics_locate_document_text_without_echoing_it(self):
        marker = 'private-fixture-' + 'marker-123'
        for mode, code in (('escape', 'D05'), ('value', 'D10'), ('ambiguous', 'W04'),
                           ('rejected', 'D13'), ('symbol', 'D14'), ('duplicate-field', 'D02'),
                           ('unknown-field', 'D02'), ('fact-status', 'D02'), ('fact-anchor', 'D08'),
                           ('fact-duplicate', 'D03'), ('fact-fields', 'D02'), ('anchor', 'D03')):
            with self.subTest(mode=mode):
                self.paths = self.clean.copy()
                if mode == 'escape':
                    self.paths[ACCEPTANCE] += f'\n[Outside](../../../../{marker})\n'.encode()
                elif mode == 'value':
                    edit(self.paths, SETTINGS, '| 1,024 |', f'| {marker} |')
                    self.paths[ACCEPTANCE] += f'\n[999 {marker}](settings.md#commit-capacity-default)\n'.encode()
                elif mode == 'ambiguous':
                    metadata(self.paths, s.JSON_PATHS[0], lambda v: (
                        v['entities']['example.writer']['forms'].append(marker),
                        v['entities']['example.acceptance']['forms'].append(marker)))
                    self.paths[ACCEPTANCE] += f'\n{marker}\n'.encode()
                elif mode == 'rejected':
                    metadata(self.paths, s.JSON_PATHS[0], lambda v:
                        v['entities']['example.writer']['rejected_forms'].append(
                            dict(text=marker, replacement=marker + '-replacement', reason='Synthetic example.')))
                    self.paths[ACCEPTANCE] += f'\n{marker}\n'.encode()
                elif mode == 'symbol':
                    metadata(self.paths, s.JSON_PATHS[0], lambda v:
                        v['entities']['example.commit-capacity']['symbols'].append(marker))
                elif mode in ('duplicate-field', 'unknown-field'):
                    self.paths[ACCEPTANCE] += (f'\n**{marker}:** Synthetic field.\n' *
                                              (2 if mode == 'duplicate-field' else 1)).encode()
                elif mode == 'anchor':
                    self.paths[ACCEPTANCE] += (f'\n<a id="{marker}"></a>\n' * 2).encode()
                else:
                    row = f'| <a id="synthetic-row"></a>{marker} | 3 | specified | [Fixture](#fixture-decision) |'
                    if mode == 'fact-status':
                        row = row.replace('specified', 'invalid')
                    elif mode == 'fact-anchor':
                        row = row.replace('<a id="synthetic-row"></a>', '')
                    elif mode == 'fact-fields':
                        row = row.replace('[Fixture](#fixture-decision)', '')
                    elif mode == 'fact-duplicate':
                        row += '\n' + row.replace('synthetic-row', 'second-row')
                    edit(self.paths, SETTINGS, '| <a id="commit-capacity-default"></a>default | 1,024 | provisional | [Capacity qualification](#open-questions) |',
                         '| <a id="commit-capacity-default"></a>default | 1,024 | provisional | [Capacity qualification](#open-questions) |\n' + row)
                diagnostics = s.check(corpus(self.paths))
                self.assertTrue(any(d.code == code for d in diagnostics.items))
                self.assertFalse(marker in json.dumps(diagnostics.to_dict()),
                                 'document text escaped into diagnostics')


    def test_navigation_lists_registered_sections_once(self):
        metadata(self.paths, s.JSON_PATHS[1], lambda value:
                 value['documents'][0]['sections'].append(dict(
                     id='writer', path=ACCEPTANCE, anchor='writer', roles=[],
                     summary='Find the write owner.', prerequisites=[], explanatory_dependencies=[])))
        output = s.project_navigation(corpus(self.paths))['docs/generated/example-demo.md'].decode()
        navigation = output.split('## Entity index')[0]
        self.assertEqual(navigation.count('](../example/acceptance.md#writer)'), 1)
        self.assertIn('[Acceptance]', navigation)


    def test_parent_selection_expands_nested_registered_dependencies(self):
        # Only the nested section declares the external dependency. Exercise both
        # snapshots: comparison tests can select the same parent subtree in base.
        self.paths[ACCEPTANCE] += b'\n<a id="nested"></a>\n## Nested operation\n\nRead its recovery explanation.\n'
        self.paths[SETTINGS] += b'\n<a id="recovery"></a>\n## Recovery explanation\n\nResolve the request before resubmission.\n'
        def register(value):
            doc = value['documents'][0]
            doc.update(status='draft')
            del doc['approval']
            doc['sections'][0]['explanatory_dependencies'] = []
            doc['sections'].extend([
                dict(id='nested', path=ACCEPTANCE, anchor='nested', roles=[],
                     summary='Explain recovery needs.', prerequisites=[], explanatory_dependencies=[
                         dict(section='example-demo#recovery', reason='Explain request recovery.')]),
                dict(id='recovery', path=SETTINGS, anchor='recovery', roles=[],
                     summary='Recover a request.', prerequisites=[], explanatory_dependencies=[])])
        metadata(self.paths, s.JSON_PATHS[1], register)
        refresh(self.paths)
        for label in ('candidate', 'base'):
            with self.subTest(label=label):
                ctx = self.context(dict(version=1, sections=['example-demo#acceptance'], label=label))
                identity = ('base:' if label == 'base' else '') + 'example-demo#recovery'
                self.assertIn(identity, ctx.manifest['included'])
                self.assertTrue(any(r['label'] == label and identity in r['identities']
                                    for r in ctx.manifest['ranges']))


    def test_base_acceptance_selects_base_approval_and_its_dependencies(self):
        # The approval is outside the acceptance subtree and differs in candidate.
        def register(value):
            doc = value['documents'][0]
            doc['sections'][0]['explanatory_dependencies'] = []
            doc['sections'].extend([
                dict(id='decision', path=SETTINGS, anchor='fixture-decision', roles=[],
                     summary='Record approval authority.', prerequisites=[], explanatory_dependencies=[
                         dict(section='example-demo#questions', reason='Qualify this approval.')]),
                dict(id='questions', path=SETTINGS, anchor='open-questions', roles=[],
                     summary='Qualify candidate capacity.', prerequisites=[], explanatory_dependencies=[])])
        metadata(self.paths, s.JSON_PATHS[1], register)
        # Do not select the whole settings chapter incidentally through entities.
        edit(self.paths, SETTINGS, '**Reason:** It covers homes, literal values, shared defaults and [acceptance](acceptance.md#acceptance) links.',
             '**Reason:** Retain the base approval evidence.')
        base = refresh(self.paths)
        edit(self.paths, SETTINGS, 'Retain the base approval evidence.', 'Use the candidate approval evidence.')
        edit(self.paths, ACCEPTANCE, '**Result:** Return `Conflict`', '**Result:** Report `Conflict`')
        candidate = refresh(self.paths)
        candidate.base = base
        ctx = s.select_context(candidate, dict(version=1, sections=['example-demo#questions'],
            required_test_reviews=['example-demo#test-stale-revision']))
        for selector in ('fixture-decision', 'questions'):
            self.assertIn('base:example-demo#' + selector, ctx.manifest['included'])
        decision = next(r for r in ctx.manifest['ranges']
                        if r['label'] == 'base' and 'base:example-demo#fixture-decision' in r['identities'])
        source = base.markdown[decision['path']].range_bytes(decision['start'], decision['end'])
        self.assertIn(b'Retain the base approval evidence.', source)
        self.assertNotIn(b'Use the candidate approval evidence.', source)


    def test_automatic_decisions_expand_homes_and_dependencies_until_closure(self):
        for mode in ('approval', 'removal', 'approval-chain'):
            with self.subTest(mode=mode):
                self.paths = self.clean.copy()
                self.paths[SETTINGS] += b'\n<a id="selection"></a>\n## Selection\n\nStart with this narrow assignment.\n'
                edit(self.paths, SETTINGS, '**Reason:** It covers homes, literal values, shared defaults and [acceptance](acceptance.md#acceptance) links.',
                     '**Reason:** Use [commit capacity](#commit-capacity) to explain the selected policy.')
                def sections(value):
                    doc = value['documents'][0]
                    doc['sections'].extend([
                        dict(id=identity, path=SETTINGS, anchor=anchor, roles=[], summary=summary,
                             prerequisites=[], explanatory_dependencies=deps)
                        for identity, anchor, summary, deps in (
                            ('selection', 'selection', 'Start a narrow assignment.', []),
                            ('decision', 'fixture-decision', 'Record the approval authority.',
                             [dict(section='example-demo#questions', reason='Explain recovery qualification.')]),
                            ('questions', 'open-questions', 'Qualify candidate capacity.',
                             [dict(section='example-demo#reference', reason='Read supporting evidence.')]),
                            ('reference', 'reference', 'Locate refusal evidence.',
                             [dict(section='example-demo#decision', reason='Return to the governing choice.')]))])
                    if mode == 'removal':
                        doc['status'] = 'draft'
                        del doc['approval']
                    elif mode == 'approval-chain':
                        doc['approval']['decision'] = 'authority#decision'
                        value['inventory'].append(dict(path='docs/example/authority.md', kind='specification'))
                        value['documents'].append(dict(
                            id='authority', title='Authority', status='approved',
                            approval=dict(authority='fixture', decision='example-demo#fixture-decision'),
                            purpose='Record delegated approval.', audience='Authors.', scope='One approval.', non_goals='Other policies.',
                            navigation=dict(path='docs/generated/authority.md'), scenarios=[],
                            sections=[dict(id='main', path='docs/example/authority.md', anchor='authority-section',
                                           roles=corpus(self.clean).contract['roles'], summary='Find delegated approval evidence.',
                                           prerequisites=[], explanatory_dependencies=[])]))
                metadata(self.paths, s.JSON_PATHS[1], sections)
                if mode == 'approval-chain':
                    self.paths['docs/example/authority.md'] = b'<a id="authority-section"></a>\n# Authority\n\nDelegated approval applies here.\n\n<a id="decision"></a>\n## Decision\n\nUse the declared approval source.\n'
                refresh(self.paths)
                assignment = dict(version=1, sections=['example-demo#selection'])
                if mode == 'removal':
                    assignment['removal_decisions'] = {'example-demo#req-removed': 'example-demo#fixture-decision'}
                ctx = self.context(assignment)
                for identity in ('example-demo#questions', 'example-demo#reference', 'example.commit-capacity'):
                    self.assertIn(identity, ctx.manifest['included'])
                if mode == 'approval-chain':
                    self.assertIn('authority#decision', ctx.manifest['included'])
                self.assertIn(b'Qualify candidate capacity', ctx.content)


    def test_added_home_selects_owning_document_approval_and_decision_dependencies(self):
        def separate_documents(value):
            doc = value['documents'][0]
            doc.update(status='draft', scenarios=[], gaps=corpus(self.clean).contract['roles'])
            del doc['approval']
            settings = doc['sections'].pop()
            doc['sections'][0]['explanatory_dependencies'] = []
            authority = copy.deepcopy(doc)
            authority.update(id='settings', title='Settings authority', status='approved',
                             approval=dict(authority='fixture', decision='settings#fixture-decision'),
                             navigation=dict(path='docs/generated/settings.md'),
                             sections=[settings, dict(id='decision', path=SETTINGS, anchor='fixture-decision',
                                 roles=[], summary='Record approval authority.', prerequisites=[],
                                 explanatory_dependencies=[dict(section='settings#questions', reason='Qualify this approval.')]),
                                 dict(id='questions', path=SETTINGS, anchor='open-questions', roles=[],
                                      summary='Qualify candidate capacity.', prerequisites=[], explanatory_dependencies=[])])
            settings.update(prerequisites=[], roles=corpus(self.clean).contract['roles'])
            value['documents'].append(authority)
            doc['sections'].append(dict(id='writer-only', path=ACCEPTANCE, anchor='writer', roles=[],
                summary='Select the writer policy.', prerequisites=[], explanatory_dependencies=[]))
        metadata(self.paths, s.JSON_PATHS[1], separate_documents)
        def move_homes(value):
            for entity in value['entities'].values():
                entity['scope'].append('settings')
                if entity['home']['section'] == 'example-demo#settings':
                    entity['home']['section'] = 'settings#settings'
        metadata(self.paths, s.JSON_PATHS[0], move_homes)
        edit(self.paths, SETTINGS, '**Reason:** It covers homes, literal values, shared defaults and [acceptance](acceptance.md#acceptance) links.',
             '**Reason:** Approval uses [call capacity](#call-capacity).')
        edit(self.paths, ACCEPTANCE, 'The writer processes write requests.',
             'The writer processes write requests using [commit capacity](settings.md#commit-capacity).')
        refresh(self.paths)
        ctx = self.context(dict(version=1, sections=['example-demo#writer-only']))
        self.assertIn('settings#fixture-decision', ctx.manifest['included'])
        self.assertIn('settings#questions', ctx.manifest['included'])
        self.assertIn('example.call-capacity', ctx.manifest['included'])
        # The added Acceptance home links a byte policy, but its links do not expand homes.
        self.assertNotIn('example.log-group-limit', ctx.manifest['included'])



class DeclarationTests(CorpusFixture, unittest.TestCase):
    def test_every_role_preserves_contract_order(self):
        for role in ('requirements', 'decisions', 'questions', 'reference', 'acceptance'):
            with self.subTest(role=role):
                self.paths = self.clean.copy()
                def reorder(v):
                    first, last = v['documents'][0]['sections']
                    last['roles'].remove(role)
                    first['roles'].append(role)
                metadata(self.paths, s.JSON_PATHS[1], reorder)
                self.red_green('D15')

    def test_scenario_follows_requirement_tests_without_a_tests_field(self):
        # Put the test in a distinct manifest section and remove incidental dependencies.
        text = self.paths[ACCEPTANCE].decode()
        first = text.index('<a id="test-stale-revision">')
        test = text[first:]
        self.paths[ACCEPTANCE] = text[:first].replace('**Tests:** [Stale request](#test-stale-revision).', '**Tests:** [Stale request](acceptance-test-stale-request.md#test-stale-revision).', 1).replace('**Tests:** [Stale request](#test-stale-revision).', '').replace('](#test-stale-revision)', '](acceptance-test-stale-request.md#test-stale-revision)').encode()
        self.paths['docs/example/acceptance-test-stale-request.md'] = test.replace('](#req-stale-revision)', '](acceptance.md#req-stale-revision)').replace('](#writer)', '](acceptance.md#writer)').replace('](#acceptance)', '](acceptance.md#acceptance)').replace('](#acceptance-stale-failure)', '](acceptance.md#acceptance-stale-failure)').encode()
        def update(v):
            v['inventory'].append({'path': 'docs/example/acceptance-test-stale-request.md', 'kind': 'specification'})
            v['documents'][0]['sections'][0]['explanatory_dependencies'] = []
            v['documents'][0]['sections'].append(dict(id='test', path='docs/example/acceptance-test-stale-request.md', anchor='test-stale-revision', roles=[], summary='Acceptance evidence.', prerequisites=[], explanatory_dependencies=[]))
        metadata(self.paths, s.JSON_PATHS[1], update)
        c = refresh(self.paths)
        ctx = s.select_context(c, {'version': 1, 'sections': ['example-demo#settings'], 'scenarios': ['example-demo#stale-revision']})
        self.assertIn('example-demo#test', ctx.manifest['included'])

    def test_moving_requirement_between_documents_preserves_identity(self):
        base = corpus(self.paths)
        def move(v):
            document = v['documents'][0]
            document['id'] = 'moved-demo'
            document['approval']['decision'] = 'moved-demo#fixture-decision'
            document['scenarios'] = ['moved-demo#stale-revision']
            for section in document['sections']:
                section['prerequisites'] = [x.replace('example-demo#', 'moved-demo#') for x in section['prerequisites']]
                for dep in section['explanatory_dependencies']:
                    dep['section'] = dep['section'].replace('example-demo#', 'moved-demo#')
        metadata(self.paths, s.JSON_PATHS[1], move)
        def homes(v):
            for e in v['entities'].values():
                e['scope'] = ['moved-demo']
                e['home']['section'] = e['home']['section'].replace('example-demo#', 'moved-demo#')
        metadata(self.paths, s.JSON_PATHS[0], homes)
        candidate = refresh(self.paths)
        self.assertEqual(s.requirement_changes(base, candidate).changes, [])
        edit(self.paths, ACCEPTANCE, '**Result:** Return', '**Result:** Report')
        change = s.requirement_changes(base, corpus(self.paths)).changes
        self.assertEqual([item['kind'] for item in change], ['changed'])
        self.assertEqual(change[0]['added_tests'], [])
        self.assertEqual(change[0]['removed_tests'], [])

    def test_trace_anchors_require_type_prefix_and_nonempty_kebab_identity(self):
        for old, invalid in (('req-stale-revision', 'stale-revision-rule'),
                             ('test-stale-revision', 'stale-revision-test'),
                             ('req-stale-revision', 'req-'),
                             ('test-stale-revision', 'test-'),
                             ('req-stale-revision', 'req-Bad_identity')):
            with self.subTest(anchor=invalid):
                self.paths = self.clean.copy()
                edit(self.paths, ACCEPTANCE, old, invalid)
                self.red_green('D02')

    def test_trace_identities_are_unique_across_documents_and_retired_records(self):
        for anchor, kind in (('req-stale-revision', 'Requirement'),
                             ('test-stale-revision', 'Acceptance test')):
            with self.subTest(kind=kind):
                self.paths = self.clean.copy()
                other = 'docs/example/other.md'
                self.paths[other] = (f'<a id="other"></a>\n# Other\n\nA second document.\n\n'
                                     f'<a id="{anchor}"></a>\n### {kind}: another title\n\n'
                                     '**Status:** retired.\n').encode()
                def add_document(v):
                    v['inventory'].append({'path': other, 'kind': 'specification'})
                    v['documents'].append(dict(id='other', title='Other', status='draft',
                        purpose='Test identities', audience='Test authors', scope='Identity checking',
                        non_goals='Execution', navigation={'path': 'docs/generated/other.md'},
                        sections=[dict(id='other', path=other, anchor='other', roles=[],
                            summary='Duplicate identities', prerequisites=[], explanatory_dependencies=[])],
                        scenarios=[], gaps=corpus(self.clean).contract['roles']))
                metadata(self.paths, s.JSON_PATHS[1], add_document)
                self.red_green('D03')

    def test_missing_source_is_visible_io_failure(self):
        del self.paths[SETTINGS]
        self.red_green("D27")

    def test_traceability_is_reciprocal(self):
        edit(self.paths, ACCEPTANCE, '**Tests:** [Stale request](#test-stale-revision).', '**Tests:** None.')
        self.red_green("D29")

    def test_acceptance_case_is_identified_by_its_permanent_anchor(self):
        edit(self.paths, ACCEPTANCE, '### Acceptance test: stale request', '### Stale request')
        c = refresh(self.paths)
        self.assertEqual(c.declarations['example-demo#test-stale-revision']['kind'], 'Acceptance test')
        edit(self.paths, ACCEPTANCE, '**Requirements:** [Stale-revision requirement](#req-stale-revision).', '**Requirements:** None.')
        self.assertIn('D28', self.codes())

    def test_required_document_roles_are_not_optional_for_approval(self):
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v["documents"][0]["sections"][1]["roles"].remove("reference"))
        self.red_green("D15")

    def test_unresolved_contract_blocks_approval(self):
        metadata(self.paths, s.JSON_PATHS[1], lambda v: v["documents"][0].update(unresolved_contracts=["example-demo#fixture-decision"]))
        self.red_green("D21")

    def test_fixture_authority_diagnostic_names_the_production_fix(self):
        result = s.check(s.load_corpus(s.Snapshot.from_mapping(self.clean)))
        self.assertTrue(any("authority 'fixture' is accepted only in fixture mode; use operator or delegated" in d.message
                            for d in result.errors), result.errors)

    def test_fixture_approval_does_not_authorize_production(self):
        c = s.load_corpus(replace(s.Snapshot.from_mapping(self.paths), fixture=False))
        self.assertIn("D02", {d.code for d in s.check(c).errors})
        self.assertTrue(s.check(corpus(self.clean)).ok)

    def test_failure_declaration_requires_each_field(self):
        for field_name in corpus(self.paths).contract["failure_fields"]:
            self.paths = self.clean.copy()
            edit(self.paths, ACCEPTANCE, f'**{field_name}:**', f'**Omitted {field_name}:**')
            self.red_green("D30")

    def test_missing_recovery_can_be_explicit_and_explained(self):
        edit(self.paths, ACCEPTANCE, '**Recovery:** Read current state and prepare a new request.', '**Recovery:** none. This fixture cannot recover.')
        self.assertTrue(s.check(refresh(self.paths)).ok)


class MetadataTypeTests(CorpusFixture, unittest.TestCase):
    def test_all_declared_metadata_types_fail_visibly_instead_of_crashing(self):
        # Every probe changes JSON only. Build the unchanged Markdown fixture
        # once, then copy its parsed tree so a probe cannot affect another probe.
        parse = s.parse_markdown
        fixture_diagnostics = s.Diagnostics()
        parsed = {path: (self.clean[path].decode(), parse(path, self.clean[path].decode(), fixture_diagnostics))
                  for path in (ACCEPTANCE, SETTINGS)}
        self.assertFalse(fixture_diagnostics.errors)
        def fixture_markdown(path, text, diagnostics):
            if path in parsed and parsed[path][0] == text:
                return copy.deepcopy(parsed[path][1], {id(token): token for token in parsed[path][1].tokens})
            return parse(path, text, diagnostics)
        probes = 0
        with patch.object(s, "parse_markdown", side_effect=fixture_markdown):
            for path in s.JSON_PATHS:
                original = json.loads(self.clean[path])
                slots = []
                def visit(value, keys=()):
                    if isinstance(value, dict):
                        for key, child in value.items():
                            slots.append(keys + (key,))
                            visit(child, keys + (key,))
                    elif isinstance(value, list):
                        for index, child in enumerate(value):
                            slots.append(keys + (index,))
                            visit(child, keys + (index,))
                visit(original)
                for keys in slots:
                    for wrong_type in (None, 0, {}, True):
                        value = copy.deepcopy(original)
                        target = value
                        for key in keys[:-1]:
                            target = target[key]
                        target[keys[-1]] = wrong_type
                        paths = self.clean.copy()
                        paths[path] = s.canonical(value)
                        result = s.check(corpus(paths))
                        self.assertFalse(result.ok, (path, keys, wrong_type))
                        probes += 1
        print(f'malformed metadata: {probes} invalid inputs rejected')
        self.assertTrue(s.check(corpus(self.clean)).ok)




class MinimalExampleTests(unittest.TestCase):
    def test_unstaged_chapter_rename_checks_candidate_paths_and_missing_declarations(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = miniature()
            for path, content in paths.items():
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
            subprocess.run(['git', 'init', '-q', directory], stdin=subprocess.DEVNULL, check=True)
            subprocess.run(['git', '-C', directory, 'add', '.'], stdin=subprocess.DEVNULL, check=True)
            old = 'docs/example/settings.md'
            new = 'docs/example/batch-limits.md'
            (root / old).rename(root / new)
            for path, content in paths.items():
                target = root / (new if path == old else path)
                target.write_text(content.decode().replace('settings.md', 'batch-limits.md').replace('# Settings\n', '# Batch limits\n'))
            c = s.load_corpus(s.Snapshot.from_git(root, fixture=True))
            self.assertTrue((result := s.check(c, _freshness=False)).ok, result.errors)
            (root / new).unlink()
            broken = s.check(s.load_corpus(s.Snapshot.from_git(root, fixture=True)), _freshness=False)
            self.assertIn('D27', {d.code for d in broken.errors})

    def test_checker_parses_under_the_minimum_supported_python_grammar(self):
        import ast
        ast.parse(Path(s.__file__).read_text(), feature_version=(3, 11))

    def test_published_example_is_the_checked_fixture_in_an_independent_repository(self):
        fixture = Path(__file__).parent / 'fixtures/minimal'
        paths = {p.relative_to(fixture).as_posix(): p.read_bytes() for p in fixture.rglob('*') if p.is_file()}
        chapter = (Path(s.__file__).resolve().parents[3] / 'docs/specs/spec-system/minimal-corpus.md').read_text()
        tokens = s.MarkdownIt('commonmark').parse(chapter)
        fenced = [t.content.encode() for t in tokens if t.type == 'fence' and t.info in ('json', 'markdown')]
        self.assertEqual(sorted(paths.values()), sorted(fenced))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, data in paths.items():
                destination = root / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data)
            subprocess.run(['git', '-C', str(root), 'init', '-q'], stdin=subprocess.DEVNULL, check=True)
            result = subprocess.run([__import__('sys').executable, '-B', s.__file__, 'check', '--root', str(root)], stdin=subprocess.DEVNULL, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn(b'0 errors', result.stdout)
            self.assertFalse((root / 'rules/writing.md').exists())

    def test_pre_adoption_base_has_no_requirements_but_normal_missing_metadata_fails(self):
        source = s.Snapshot.from_mapping({'README.md': '# Existing project\n'})
        base = s.load_corpus(source, comparison=True)
        self.assertEqual(base.declarations, {})
        self.assertTrue(s.check(base).ok)
        self.assertFalse(s.check(s.load_corpus(source)).ok)
        fixture = Path(__file__).parent / 'fixtures/minimal'
        paths = {p.relative_to(fixture).as_posix(): p.read_bytes() for p in fixture.rglob('*') if p.is_file()}
        candidate = s.load_corpus(s.Snapshot.from_mapping(paths, fixture=True))
        self.assertEqual([c['kind'] for c in s.requirement_changes(base, candidate).changes], ['new'])

    def test_documented_vocabulary_agrees_with_the_machine_contract(self):
        path = Path(s.__file__).resolve().parents[3] / 'docs/specs/spec-system/source-formats.md'
        text = re.sub(r'\[(`[^`]+`)\]\([^)]*\)', r'\1', path.read_text())
        contract = json.loads(s.REFERENCE.read_text())
        for key, values in contract.items():
            if isinstance(values, list) and key != 'group_separators':
                self.assertIn('| `' + key + '` | ' + ', '.join('`' + value + '`' for value in values) + ' |', text)
        for key, values in contract['relationship_targets'].items():
            self.assertIn('| `' + key + '` | ' + ', '.join('`' + value + '`' for value in values) + ' |', text)

    def test_valid_draft_skeleton_generates_before_registering_homes(self):
        paths = {'docs/ENTITIES.json': s.canonical(dict(version=1, entities={}, naming_rules=[])),
                 'docs/outline.md': b'<a id="outline"></a>\n# Draft outline\n\nA pending outline.\n'}
        paths['docs/DOCUMENTS.json'] = s.canonical(dict(version=1, inventory=[dict(path='docs/outline.md', kind='specification')], documents=[dict(id='outline', title='Outline', status='draft', purpose='Sketch the contract.', audience='Authors.', scope='Outline only.', non_goals='Implementation.', gaps=json.loads(s.REFERENCE.read_text())['roles'], navigation=dict(path='docs/generated/outline.md'), sections=[dict(id='main', path='docs/outline.md', anchor='outline', roles=[], summary='The draft skeleton.', prerequisites=[], explanatory_dependencies=[])], scenarios=[])]))
        paths.update(s.generate_navigation(s.load_corpus(paths)))
        self.assertTrue(s.check(s.load_corpus(paths)).ok)




if __name__ == "__main__":
    unittest.main()
