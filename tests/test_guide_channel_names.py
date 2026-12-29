"""How a guide's own way of naming channels is read: a leading country, and several channels under one name."""
import unittest

from sportsliveinfo import dictionary, linking
from sportsliveinfo.guide import named_country


def channel(cid, name, country, **more):
    return dict({"id": cid, "name": name, "country": country, "alt_names": [], "categories": ["sports"], "feeds": []}, **more)


class GuideChannelNameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.resolver = dictionary.Resolver({"channels": [
            channel("HillSport4K.it", "Hill Sport 4K", "IT"), channel("HillSport251.it", "Hill Sport 251", "IT"),
            channel("HillSport252.it", "Hill Sport 252", "IT"), channel("HillSport259.it", "Hill Sport 259", "IT", closed=True),
            channel("LakeSport3.pt", "Lake Sport 3", "PT"), channel("LakeSport3.es", "Lake Sport 3", "ES"),
            channel("LakeSport3.uk", "Lake Sport 3", "UK")]})

    def hit(self, source, name, channel_id=None):
        found = linking._dictionary_hit(self.resolver, source, name, channel_id)
        return found and found[0]

    def test_a_leading_country_is_that_country(self):
        self.assertEqual(self.hit("es_doblem", "PT | Lake Sport 3", "PT | Lake Sport 3"), "LakeSport3.pt")
        self.assertEqual(self.hit("es_doblem", "UK | Lake Sport 3", "UK | Lake Sport 3"), "LakeSport3.uk")
        self.assertEqual(self.hit("es_doblem", "Lake Sport 3", "Lake Sport 3 HD"), "LakeSport3.es")
        self.assertEqual(named_country("es_doblem", "XX | Lake Sport 3", "ES"), ("XX | Lake Sport 3", "ES"))
        self.assertEqual(named_country("es_doblem", "TV | Lake", "ES"), ("TV | Lake", "ES"))

    def test_a_name_without_4k_is_not_the_4k_channel(self):
        self.assertIsNone(self.hit("iptv_epg_it", "Hill Sport"))
        self.assertIsNone(self.hit("iptv_epg_it", "Hill Sport HD", "Hill.Sport.HD.it"))
        self.assertEqual(self.hit("iptv_epg_it", "Hill Sport 4K", "Hill.Sport.4K.it"), "HillSport4K.it")

    def test_channels_sharing_one_name_are_told_apart_by_the_guides_own_ids(self):
        self.assertEqual(self.hit("m3upt_sky_it", "Hill Sport", "HillSport251.it@SD"), "HillSport251.it")
        self.assertEqual(self.hit("m3upt_sky_it", "Hill Sport", "HillSport252.it@SD"), "HillSport252.it")
        self.assertIsNone(self.hit("m3upt_sky_it", "Hill Sport", "HillSport259.it@SD"))       # closed
        self.assertIsNone(self.hit("m3upt_sky_it", "Hill Sport", "HillSport299.it@SD"))       # not a known channel
        self.assertEqual(self.hit("m3upt_sky_it", "Hill Sport 252", "HillSport251.it@SD"), "HillSport252.it")   # a full name wins


if __name__ == "__main__":
    unittest.main()
