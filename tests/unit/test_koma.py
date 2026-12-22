"""core.koma (D-57): which pose is shown, names, and where a key goes."""
from __future__ import annotations

import json
import unittest

from syncbridge.core import koma


def answer(values, comp_fps=24.0, source_fps=24.0, kind="sequence", file="charaA.0001.png", **source):
    """The AE panel's answer for one layer; values = source seconds per comp frame."""
    src = {"name": "charaA", "kind": kind, "frameRate": source_fps, "file": file, "duration": 10.0}
    src.update(source)
    return {"comp": {"frameRate": comp_fps, "frameDuration": 1.0 / comp_fps, "duration": len(values) / comp_fps},
            "source": src, "values": values, "print": "p1", "layer": "charaA"}


def pictures(numbers, fps=24.0):
    return [n / fps for n in numbers]


class FrameMap(unittest.TestCase):
    def test_on_twos_frame_3_shows_frame_2(self):
        # the user's example: at frame 3 the pose of frame 2
        r = koma.reading(answer(pictures([0, 1, 1, 3, 3, 5])))
        self.assertEqual(koma.frame_map(r, 24, 1, 1), [(1, 1), (2, 2), (3, 2), (4, 4), (5, 4), (6, 6)])
        self.assertEqual(r["runs"], [[0, 0.0], [1, 1 / 24.0], [3, 3 / 24.0], [5, 5 / 24.0]])

    def test_fraction_shows_the_picture_that_started(self):
        r = koma.reading(answer([0.0, 0.5 / 24, 0.99 / 24, 1.0 / 24 - 1e-12, 1.5 / 24]))
        self.assertEqual([s for _f, s in koma.frame_map(r, 24, 1, 1)], [1, 1, 1, 2, 2])

    def test_origin_and_file_number(self):
        r = koma.reading(answer(pictures([0, 0, 2, 2]), file="charaA_1001.exr"))
        self.assertEqual(r["source"]["first_number"], 1001)
        self.assertEqual(koma.frame_map(r, 24, 1001, 1001), [(1001, 1001), (1002, 1001), (1003, 1003), (1004, 1003)])

    def test_render_that_starts_later_than_the_comp(self):
        # AE's comp starts at Maya 1, the character was rendered from 13
        r = koma.reading(answer(pictures([0, 0, 1]), file="charaA.0013.png"))
        r["first_from"] = koma.first_from(r, 1, (1, 100))
        self.assertEqual((r["first_from"], koma.first_frame(r, 1)), ("file", 13))
        self.assertEqual(koma.frame_map(r, 24, 1, 13), [(1, 13), (2, 13), (3, 14)])

    def test_first_frame_falls_back_to_the_origin(self):
        r = koma.reading(answer(pictures([0]), file="charaA.86400.png"))
        self.assertEqual(koma.first_from(r, 1, (1, 100)), "origin")
        movie = koma.reading(answer(pictures([0]), kind="movie", file="charaA_v002.mov"))
        self.assertEqual((koma.first_from(movie, 5, (1, 100)), koma.first_frame(movie, 5)), ("origin", 5))
        zero = koma.reading(answer(pictures([0]), file="charaA.0000.png"))      # renumbered from 0 for AE
        self.assertEqual(koma.first_from(zero, 1, (1, 100)), "origin")
        self.assertEqual(koma.first_from(zero, 0, (0, 100)), "file")

    def test_sequence_read_at_another_rate_still_counts_pictures(self):
        # AE reads sequences at 30 fps by default: picture n is still Maya frame n
        r = koma.reading(answer(pictures([0, 1, 1, 3], 30.0), source_fps=30.0))
        self.assertEqual([s for _f, s in koma.frame_map(r, 24, 1, 1)], [1, 2, 2, 4])

    def test_movie_at_another_rate_is_converted_by_time(self):
        r = koma.reading(answer(pictures([0, 5, 10, 15], 30.0), source_fps=30.0, kind="movie"))
        self.assertEqual([s for _f, s in koma.frame_map(r, 24, 1, 1)], [1, 5, 9, 13])

    def test_comp_at_half_the_rate_of_maya(self):
        r = koma.reading(answer(pictures([0, 2, 4]), comp_fps=12.0))
        self.assertEqual(koma.frame_map(r, 24, 1, 1), [(1, 1), (2, 1), (3, 3), (4, 3), (5, 5), (6, 5)])

    def test_ntsc_rates_do_not_drift(self):
        fps = 24000 / 1001.0
        numbers = [n - n % 3 for n in range(2000)]
        r = koma.reading(answer(pictures(numbers, fps), comp_fps=fps, source_fps=fps))
        self.assertEqual([s - 1 for _f, s in koma.frame_map(r, [24000, 1001], 1, 1)], numbers)

    def test_29_97_as_ae_reports_it(self):
        numbers = [n - n % 2 for n in range(3000)]
        r = koma.reading(answer(pictures(numbers, 29.97), comp_fps=29.97, source_fps=29.97))
        self.assertEqual([s - 1 for _f, s in koma.frame_map(r, [30000, 1001], 1, 1)][:1000], numbers[:1000])

    def test_backwards_and_looped(self):
        r = koma.reading(answer(pictures([4, 3, 2, 1])))
        self.assertEqual([s for _f, s in koma.frame_map(r, 24, 1, 1)], [5, 4, 3, 2])
        r = koma.reading(answer(pictures([0, 7, 8, 9]), loop=2, duration=16 / 24.0))
        self.assertEqual([s for _f, s in koma.frame_map(r, 24, 1, 1)], [1, 8, 1, 2])

    def test_no_values(self):
        with self.assertRaises(ValueError):
            koma.reading(answer([]))


class KeyFrames(unittest.TestCase):
    """The Time Remap's keys on Maya's frames (D-58)."""

    def marks(self, numbers, keys, maya=24, origin=1, first=1, comp_fps=24.0):
        data = answer(pictures(numbers), comp_fps=comp_fps)
        if keys is not None:
            data["keys"] = keys
        r = koma.reading(data)
        return koma.key_frames(r, maya, origin, koma.frame_map(r, maya, origin, first))

    def test_each_key_with_the_pose_used_there(self):
        self.assertEqual(self.marks([0, 1, 1, 3, 3, 5], pictures([0, 1, 3, 5])), [(1, 1), (2, 2), (4, 4), (6, 6)])
        self.assertEqual(self.marks([0, 0, 2, 2], pictures([0, 2]), origin=1001, first=13), [(1001, 13), (1003, 15)])

    def test_a_key_that_changes_nothing_is_a_key(self):
        self.assertEqual(self.marks([0, 0, 0, 3], pictures([0, 1, 3])), [(1, 1), (2, 1), (4, 4)])

    def test_keys_outside_the_comp_are_not_seen(self):
        self.assertEqual(self.marks([0, 0, 2, 2], [-1 / 24.0, 0.0, 2 / 24.0, 4 / 24.0]), [(1, 1), (3, 3)])

    def test_between_two_frames_from_the_next_one(self):
        self.assertEqual(self.marks([0, 0, 2, 2], [0.0, 1.5 / 24]), [(1, 1), (3, 3)])
        self.assertEqual(self.marks([0, 0, 0, 3], [0.0, 2.0005 / 24]), [(1, 1), (4, 4)])      # as AE shows it (H-AE-41)
        self.assertEqual(self.marks([0, 0, 2, 2], [0.0, 1.9995 / 24]), [(1, 1), (3, 3)])
        self.assertEqual(self.marks([0, 0, 2, 2], [0.0, 2 / 24.0 + 1e-9, 2 / 24.0]), [(1, 1), (3, 3)])     # one place

    def test_other_frame_rates(self):
        # a comp at half of Maya's rate: comp frame 1 is seen from Maya frame 3 on
        self.assertEqual([f for f, _s in self.marks([0, 1, 2], [0.0, 1 / 12.0, 2 / 12.0], comp_fps=12.0)], [1, 3, 5])
        keys = [n / 23.976 for n in range(0, 900, 7)]                              # AE's 23.976 (H-AE-9)
        self.assertEqual([f for f, _s in self.marks(list(range(900)), keys, maya=[24000, 1001], comp_fps=23.976)],
                         [1 + n for n in range(0, 900, 7)])

    def test_a_reading_without_the_keys(self):
        # read by an AE panel of 0.1.22: where the picture changes
        self.assertEqual(self.marks([0, 1, 1, 3], None), [(1, 1), (2, 2), (4, 4)])
        self.assertEqual(self.marks([0, 1, 1, 3], []), [])

    def test_with_an_expression_where_the_picture_changes(self):
        # linked to another layer (D-61): the AE panel tells None instead of the layer's own keys
        def marks(numbers, **rates):
            data = dict(answer(pictures(numbers), comp_fps=rates.get("comp_fps", 24.0)), keys=None)
            r = koma.reading(data)
            self.assertIn("keys", r)                                        # told: not read once more for them
            return koma.key_frames(r, 24, 1, koma.frame_map(r, 24, 1, 1))
        self.assertEqual(marks([0, 0, 2, 2, 2, 5, 6]), [(1, 1), (3, 3), (6, 6), (7, 7)])
        self.assertEqual(marks([0, 0.5, 1, 1.5, 2]), [(1, 1), (3, 2), (5, 3)])     # half speed: a picture for two frames
        self.assertEqual(marks([3, 3, 3]), [(1, 4)])
        self.assertEqual(marks([4, 3, 3, 4]), [(1, 5), (2, 4), (4, 5)])            # backwards, and the same picture again
        self.assertEqual(marks([0, 1, 1], comp_fps=12.0), [(1, 1), (3, 2)])

    def test_label(self):
        self.assertEqual(koma.key_label("charaA", 3, 8, 2), u"charaA キー 3/8  使い 2F")


class WarpKeys(unittest.TestCase):
    FRAMES = [(1, 1), (2, 2), (3, 2), (4, 4), (5, 4), (6, 4)]

    def test_step_keys_and_the_poses_outside_the_comp(self):
        keys = koma.warp_keys(self.FRAMES, (-1, 8))
        self.assertEqual(keys, [(-1, -1), (0, 0), (1, 1), (2, 2), (4, 4), (7, 7), (8, 8)])
        for frame, shown in ((-1, -1), (0, 0), (2, 2), (3, 2), (3.5, 2), (6, 4), (7, 7), (8, 8)):
            self.assertEqual(koma.shown_frame(keys, frame), shown)

    def test_every_frame_reads_back(self):
        keys = koma.warp_keys(self.FRAMES, (1, 6))
        self.assertEqual([(f, koma.shown_frame(keys, f)) for f, _s in self.FRAMES], self.FRAMES)

    def test_hold_into_the_frame_after_the_comp(self):
        # the last held frame is followed by the same number: no key is needed
        self.assertEqual(koma.warp_keys([(1, 1), (2, 3)], (1, 3)), [(1, 1), (2, 3)])

    def test_counts(self):
        self.assertEqual(koma.held_frames(self.FRAMES), 3)
        self.assertEqual(koma.warp_keys([], (1, 5)), [])
        self.assertEqual(koma.shown_frame([], 7), 7)


class Pictures(unittest.TestCase):
    """Which other pictures to keep when one is corrected (D-59)."""

    def test_only_frames_the_time_remap_uses(self):
        used = koma.pictures([(1, 1), (2, 1), (3, 3), (4, 3), (5, 5), (6, 5)])
        self.assertEqual(used, [1, 3, 5])
        for shown, around in ((1, (None, 3)), (3, (1, 5)), (5, (3, None))):
            self.assertEqual(koma.neighbours(used, shown), around)

    def test_back_and_forth_is_in_the_order_of_the_pictures(self):
        used = koma.pictures([(1, 9), (2, 9), (3, 4), (4, 6), (5, 9), (6, 4)])
        self.assertEqual((used, koma.neighbours(used, 6)), ([4, 6, 9], (4, 9)))

    def test_a_picture_strictly_between_two_keys(self):
        self.assertTrue(koma.any_between([1, 3, 5], 1, 5))
        self.assertFalse(koma.any_between([1, 3, 5], 3, 5))
        self.assertFalse(koma.any_between([1, 3, 5], 3.0, 4.0))
        self.assertEqual(koma.pictures([]), [])


class MovedKey(unittest.TestCase):
    ONES = [(1, 10.0), (2, 20.0), (3, 30.0), (4, 40.0)]
    TWOS = [(2, 20.0), (4, 40.0)]

    def test_new_key_at_the_held_frame(self):
        self.assertEqual(koma.moved_key(self.TWOS, [(2, 20.0), (3, 99.0), (4, 40.0)], 3), {"value": 99.0, "had": None})

    def test_key_there_already_keeps_its_old_value_to_restore(self):
        after = [(1, 10.0), (2, 20.0), (3, 99.0), (4, 40.0)]
        self.assertEqual(koma.moved_key(self.ONES, after, 3), {"value": 99.0, "had": 30.0})

    def test_first_key_of_a_channel(self):
        self.assertEqual(koma.moved_key([], [(3, 5.0)], 3), {"value": 5.0, "had": None})

    def test_what_is_left_alone(self):
        for label, after, frame in (
                ("deleted", [(1, 10.0), (2, 20.0), (4, 40.0)], 3),
                ("unchanged", self.ONES, 3),
                ("another frame", [(1, 10.0), (2, 21.0), (3, 30.0), (4, 40.0)], 3),
                ("the whole curve offset", [(t, v + 5) for t, v in self.ONES], 3),
                ("a key dragged onto it", [(1, 10.0), (3, 20.0), (4, 40.0)], 3),
                ("a bake", [(t, 0.0) for t in range(1, 20)], 3)):
            with self.subTest(label):
                self.assertIsNone(koma.moved_key(self.ONES, after, frame))


    def test_poses_keyed_at_two_frames(self):
        after = [(2, 20.0), (3, 99.0), (4, 40.0), (5, 77.0)]
        self.assertEqual(koma.moved_keys(self.TWOS, after, [3, 5]),
                         [(3, {"value": 99.0, "had": None}), (5, {"value": 77.0, "had": None})])
        self.assertEqual(koma.moved_keys(self.TWOS, after + [(9, 1.0)], [3, 5]), [])     # a change elsewhere: a bake
        self.assertEqual(koma.moved_keys(self.TWOS, after, []), [])


class Names(unittest.TestCase):
    def test_the_same_character(self):
        for maya, ae in (("charaA_rig", "charaA"), ("charaA_rig", "c010_charaA_cel"), ("charaA:root", "charaA_[0001-0100].png"),
                         ("charaA_rig:charaA_grp", "charaA.0001.png"), ("chara_A", "charaA_line"), ("taro_school_rig", "taro"),
                         (u"太郎_rig", u"太郎_セル"), ("CharaB_RIG", "charab"), ("taro_rig", "tarocel"), ("char", "char.[0001-0024].png"),
                         ("PAN_CHAR", "char"), ("taro_01", "taro_01_bty"), (u"ｃｈａｒａＡ", "charaA")):
            with self.subTest(maya=maya, ae=ae):
                self.assertGreater(koma.name_score(maya, ae), 0.0)

    def test_another_character(self):
        for maya, ae in (("charaA_rig", "charaB_cel"), ("chara_A", "chara_B"), ("charaA", "charaAB"), ("taro_01", "taro_02"),
                         ("taro_school", "taro_winter"), ("charaA_rig", "BG"), ("charaA_rig", "A"), ("rig", "cel"), ("", "x"),
                         ("taro", "jiro_cel"), ("charaA_rig", u"背景")):
            with self.subTest(maya=maya, ae=ae):
                self.assertEqual(koma.name_score(maya, ae), 0.0)

    def test_a_closer_name_scores_higher(self):
        self.assertGreater(koma.name_score("taro", "taro_cel"), koma.name_score("taro", "taro_hat_cel"))


def layer(name, index, mark="p"):
    return {"comp_id": 1, "comp": "c010", "layer_id": index, "layer": name, "print": mark}


class FindLinks(unittest.TestCase):
    def chars(self, *names):
        return [koma.new_character(n, [{"name": "|" + n, "uuid": n}]) for n in names]

    def found(self, chars, layers):
        out = koma.find_links(chars, layers)
        return [out[c["id"]]["layer"] if c["id"] in out else None for c in chars]

    def test_each_character_gets_its_layer(self):
        chars = self.chars("charaA_rig", "charaB_rig", "prop_rig")
        layers = [layer("charaB_cel", 1, "b"), layer("charaA_cel", 2, "a"), layer("BG", 3, "g")]
        self.assertEqual(self.found(chars, layers), ["charaA_cel", "charaB_cel", None])

    def test_passes_with_the_same_remap_are_one_answer(self):
        layers = [layer("charaA_line", 1, "a"), layer("charaA_col", 2, "a")]
        self.assertEqual(self.found(self.chars("charaA_rig"), layers), ["charaA_line"])

    def test_passes_with_different_remaps_are_left_to_the_user(self):
        layers = [layer("charaA_line", 1, "a"), layer("charaA_col", 2, "b")]
        self.assertEqual(self.found(self.chars("charaA_rig"), layers), [None])

    def test_two_characters_for_one_layer_are_left_to_the_user(self):
        chars = self.chars("taro_school", "taro_winter")
        self.assertEqual(self.found(chars, [layer("taro", 1)]), [None, None])

    def test_the_users_choice_stays(self):
        chars = self.chars("charaA_rig", "charaB_rig")
        chars[0].update(link=layer("charaB_cel", 1), link_by="manual")
        chars[1].update(link=None, link_by="manual")                 # "つながない"
        self.assertEqual(koma.find_links(chars, [layer("charaA_cel", 2), layer("charaB_cel", 1)]), {})

    def test_the_member_name_counts_when_the_row_was_renamed(self):
        chars = self.chars("charaA_rig")
        chars[0]["name"] = u"主人公"
        self.assertEqual(self.found(chars, [layer("charaA_cel", 1)]), ["charaA_cel"])


class Store(unittest.TestCase):
    def test_round_trip(self):
        store = koma.empty_store()
        item = koma.new_character("charaA", [{"name": "|charaA_rig", "uuid": "U"}])
        item["link"] = {"comp_id": 1, "comp": "c", "layer_id": 2, "layer": "charaA"}
        store["remaps"][koma.link_key(item["link"])] = koma.reading(answer(pictures([0, 0, 2])))
        store["characters"].append(item)
        again = koma.load_store(json.loads(json.dumps(koma.dump_store(store))),
                                json.loads(json.dumps(koma.dump_remaps(store))))
        self.assertEqual(again, store)
        self.assertEqual(koma.remap_of(again, again["characters"][0])["count"], 3)
        self.assertFalse(koma.is_active(again, koma.new_character("b", [])))
        self.assertTrue(koma.is_active(again, again["characters"][0]))
        again["enabled"] = False
        self.assertFalse(koma.is_active(again, again["characters"][0]))
        self.assertIs(koma.character(again, item["id"]), again["characters"][0])

    def test_a_newer_scene_is_refused(self):
        with self.assertRaises(ValueError):
            koma.load_store({"schema_version": 99})

    def test_the_nearest_member_owns_a_node(self):
        roots = [("|charaA", "a"), ("|charaA|prop", "p"), ("|charaA2", "a2")]
        self.assertEqual(koma.owner_of(["|charaA|hip|arm"], roots), "a")
        self.assertEqual(koma.owner_of(["|charaA|prop|x"], roots), "p")
        self.assertEqual(koma.owner_of(["|charaA2|x"], roots), "a2")
        self.assertIsNone(koma.owner_of(["|bg|x"], roots))

    def test_names_and_keys(self):
        self.assertEqual(koma.unique_name("a", ["a", "a (2)"]), "a (3)")
        self.assertEqual(koma.link_key({"comp_id": 1, "layer_id": 2, "comp": "c", "layer": "l"}), ("id", 1, 2))
        self.assertEqual(koma.link_key({"comp": "c", "layer": "l"}), ("name", "c", "l"))
        for name, number in (("a.0001.png", 1), ("a_1001.exr", 1001), ("0100.png", 100), ("a_v002.0010.png", 10),
                             ("a_v002_final.png", None), (None, None)):
            self.assertEqual(koma.first_number(name), number)


if __name__ == "__main__":
    unittest.main()
