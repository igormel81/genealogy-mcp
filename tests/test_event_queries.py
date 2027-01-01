"""Read-only event queries over fictional family archives and GEDCOM files."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from genealogy_mcp import project, server


GEDCOM = (Path(__file__).resolve().parents[1] / "docs/family.ged").read_text(encoding="utf-8")


class EventQueries(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.ged = self.folder / "family.ged"
        self.ged.write_text(GEDCOM, encoding="utf-8")
        self.archive = self.folder / "family_tree.json"
        self.archive.write_text(json.dumps({
            "root_person_id": "I1",
            "people": [
                {"id": "I1", "display_name": "Ana Vale", "identity_source_ids": ["S1"],
                 "birth": {"date": "1900-06-02", "source_ids": ["S1", "S1"]},
                 "birth_alternatives": [{"date": "1900-03", "source_ids": ["S2"]}],
                 "residences": [{"date": "1921", "place": "Porto", "place_event_kind": "education",
                                 "note": "Night school", "source_ids": ["S1", "missing"]},
                                {"place": "Lisbon", "note": "a" * 550}]},
                {"id": "I2", "display_name": "Leo Reed"},
            ],
            "families": [{"id": "F1", "partners": ["I1", "I2"], "source_ids": ["S1"],
                          "marriage": {"date": "1923", "place_as_recorded": "Faro"}}],
            "sources": [{"id": "S1", "title": "Census", "locator": "Vol 2", "scope": "Transcript"},
                        {"id": "S2", "title": "Note", "hidden": True}],
        }), encoding="utf-8")

    def test_gedcom_timeline_keeps_repeated_facts_and_their_own_pages(self):
        result = server.project_timeline(str(self.ged), "I1")
        events = result["items"]
        self.assertEqual([x["event"] for x in events], [
            "birth", "christening", "birth", "occupation", "marriage", "divorce", "death", "residence"])
        self.assertEqual(events[0]["date"], "3 APR 1900")
        self.assertEqual(events[0]["place"], "Braga")
        self.assertEqual(events[0]["pages"], {"S1": ["Folio 4"]})
        self.assertEqual(events[2]["place"], "Porto")
        self.assertEqual(events[2]["source_ids"], ["S1"])
        self.assertEqual(events[2]["pages"], {"S1": ["Folio 12v", "Folio 13"]})
        self.assertIn("Weaver", events[3]["note"])
        self.assertEqual(events[3]["date"], "FROM 1919 TO 1922")
        self.assertEqual(events[4]["record_id"], "F1")
        self.assertCountEqual(events[4]["person_ids"], ["I1", "I2"])
        self.assertEqual(events[6]["broken_source_ids"], ["S9"])
        self.assertEqual(events[7]["inline_sources"], ["Family letter\nUndated"])
        self.assertEqual(result["people"], {"I1": "Ana Vale", "I2": "Leo Reed"})
        self.assertEqual(server.project_timeline(str(self.ged), "I3")["items"], [])

    def test_gedcom_citations_do_not_treat_prose_as_a_reference(self):
        result = server.project_citations(str(self.ged), "S1")
        self.assertEqual(result["counts"], {"record": 1, "event": 3})
        self.assertEqual([x["record_id"] for x in result["items"]], ["I1", "I1", "F1", "I1"])
        self.assertEqual(result["items"][2]["pages"], {"S1": ["Marriages, 21"]})
        self.assertEqual(result["items"][3]["field"], "source_ids")
        self.assertEqual(result["items"][3]["pages"], {"S1": ["Index, V"]})
        broken = server.project_citations(str(self.ged), "S9")
        self.assertEqual(broken["total"], 1)
        self.assertEqual(broken["items"][0]["event"], "death")
        self.assertEqual(broken["sources"], {})

    def test_evidence_locator_is_specific_to_each_assertion(self):
        result = server.project_evidence(str(self.ged), generations=0)
        self.assertEqual(result["counts"], {
            "reference_present": 3, "missing_reference": 3, "needs_locator": 1, "broken_reference": 1})
        births = [row for row in result["items"] if row["event"] == "birth"]
        self.assertEqual({row["date"]: row["citations"][0]["pages"] for row in births},
                         {"11 NOV 1900": ["Folio 12v", "Folio 13"], "3 APR 1900": ["Folio 4"]})
        residence = next(row for row in result["items"] if row["event"] == "residence")
        self.assertEqual(residence["inline_sources"], ["Family letter\nUndated"])
        self.assertEqual(residence["citations"], [])

    def test_archive_alternatives_residences_and_general_references(self):
        folder = str(self.folder)
        timeline = server.project_timeline(folder, "I1")
        rows = timeline["items"]
        self.assertEqual([row["event"] for row in rows], ["birth", "birth", "education", "marriage", "residence"])
        self.assertTrue(rows[0]["alternative"])
        self.assertFalse(rows[1]["alternative"])
        self.assertEqual(rows[1]["source_ids"], ["S1"])
        self.assertEqual(rows[2]["place"], "Porto")
        self.assertEqual(rows[2]["broken_source_ids"], ["missing"])
        self.assertEqual(rows[3]["place"], "Faro")
        self.assertEqual(len(rows[4]["note"]), 500)
        self.assertTrue(timeline["sources"]["S2"]["hidden"])
        self.assertNotIn("scope", timeline["sources"]["S1"])
        citations = server.project_citations(folder, "S1")
        self.assertEqual(citations["counts"], {"event": 2, "record": 2})
        self.assertEqual({row["field"] for row in citations["items"] if row["scope"] == "record"},
                         {"identity_source_ids", "source_ids"})
        evidence = server.project_evidence(folder)["items"]
        alternative = next(row for row in evidence if row["alternative"])
        self.assertEqual(alternative["status"], "needs_locator")
        self.assertEqual(alternative["record_level_source_ids"], ["S1"])
        self.assertEqual([source["id"] for source in alternative["citations"]], ["S2"])
        marriage = next(row for row in evidence if row["event"] == "marriage")
        self.assertEqual(marriage["status"], "missing_reference")
        self.assertEqual(marriage["record_level_source_ids"], ["S1"])

    def test_pagination_matches_whole_query_and_includes_only_relevant_labels(self):
        for tool, identifier in ((server.project_timeline, "I1"), (server.project_citations, "S1")):
            with self.subTest(tool=tool.__name__):
                whole = tool(str(self.ged), identifier)
                items = []
                for start in range(0, whole["total"], 3):
                    page = tool(str(self.ged), identifier, offset=start, limit=3)
                    self.assertEqual(page["total"], whole["total"])
                    self.assertEqual(page["counts"], whole["counts"])
                    self.assertEqual(page["next_offset"], start + 3 if start + 3 < whole["total"] else None)
                    items.extend(page["items"])
                self.assertEqual(items, whole["items"])
                self.assertEqual(tool(str(self.ged), identifier, offset=100)["items"], [])
        first = server.project_timeline(str(self.ged), "I1", limit=1)
        self.assertEqual(set(first["people"]), {"I1"})
        self.assertEqual(set(first["sources"]), {"S1"})

    def test_bad_ids_paging_and_malformed_event_links_return_errors(self):
        folder = str(self.folder)
        self.assertIn("error", server.project_timeline(folder, "absent"))
        self.assertIn("error", server.project_citations(folder, "  "))
        for args in ({"offset": -1}, {"limit": 0}, {"limit": 201}, {"offset": True}):
            with self.subTest(args=args):
                self.assertIn("error", server.project_timeline(folder, "I1", **args))
                self.assertIn("error", server.project_citations(folder, "S1", **args))
        data = json.loads(self.archive.read_text(encoding="utf-8"))
        data["people"][0]["birth"]["source_ids"] = "S10"
        self.archive.write_text(json.dumps(data), encoding="utf-8")
        self.assertIn("error", server.project_timeline(folder, "I1"))
        self.assertIn("error", server.project_citations(folder, "S1"))
        self.assertIn("error", server.project_evidence(folder))

    def test_record_links_must_be_lists_so_s1_cannot_match_s10(self):
        for field in ("source_ids", "identity_source_ids"):
            with self.subTest(field=field):
                data = {"people": [{"id": "I1", field: "S10", "birth": {"date": "1900"}}]}
                self.archive.write_text(json.dumps(data), encoding="utf-8")
                self.assertIn("error", server.project_citations(str(self.folder), "S1"))
                self.assertIn("error", server.project_evidence(str(self.folder)))

    def test_no_writes_or_changes_to_editable_projection(self):
        def contents():
            return {p.name: p.read_bytes() for p in self.folder.iterdir()}

        before = contents()
        for path in (str(self.ged), str(self.folder)):
            server.project_timeline(path, "I1")
            server.project_citations(path, "S1")
            server.project_evidence(path)
        self.assertEqual(contents(), before)
        person = project.load(str(self.ged))["people"][0]
        self.assertNotIn("_read_events", person)
        self.assertEqual(person["birth"]["date"], "11 NOV 1900")

    def test_mcp_exposes_read_only_tools_and_structured_results(self):
        async def check():
            tools = {tool.name: tool for tool in await server.server.list_tools()}
            for name, args in (("project_timeline", {"person_id": "I1"}),
                               ("project_citations", {"source_id": "S1"}),
                               ("project_evidence", {"root_person_id": "I1"})):
                with self.subTest(tool=name):
                    self.assertTrue(tools[name].annotations.read_only_hint)
                    response = await server.server.call_tool(name, {"project": str(self.ged), "limit": 1, **args})
                    self.assertEqual(len(response.structured_content["items"]), 1)

        asyncio.run(check())

    def test_http_refuses_all_three_before_loading_any_archive(self):
        with patch.object(server, "ALLOW_FILES", False), patch.object(server.events, "load") as load:
            for path in (str(self.ged), str(self.folder)):
                for tool, args in ((server.project_timeline, ("I1",)), (server.project_citations, ("S1",)),
                                   (server.project_evidence, ())):
                    self.assertIn("HTTP", tool(path, *args)["error"])
            load.assert_not_called()
