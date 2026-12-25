import unittest

from sportsliveinfo import dictionary


class WillowSecondChannelTests(unittest.TestCase):
    def test_willow_cricket_2_is_willow_xtra(self):
        self.assertEqual(dictionary.registry_service("Willow Cricket 2", "US"), "us.willow.xtra")
        self.assertEqual(dictionary.registry_service("Willow Cricket", "US"), "us.willow")


if __name__ == "__main__":
    unittest.main()
