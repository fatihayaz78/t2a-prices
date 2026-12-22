import copy
import datetime
import json
import unittest

import update_prices as up

# Text of the real pages around the prices, 22 December 2026.
PAGES = {
    "otopriz": "AC Şarj Tarifeleri TÜKETİM Tüm AC Type 2 Soketler FİYAT/BİRİM 7,92 – 9,90 TL/kWh DC Şarj Tarifeleri TÜKETİM Tüm DC CCS Soketler FİYAT/BİRİM 9,73 – 13,90 TL/kWh Mobil Şarj TÜKETİM 50 kW DC CCS - Mobil Şarj FİYAT/BİRİM 9,73 – 13,90 TL/kWh 20.01.2026",
    "trugo": "DC cihazlar için 1 kWh ücreti 12,00 TL - 14,98 TL AC cihazlar için 1 kWh ücreti 9,95 TL Muallimköy Mah.",
    "zes": "FİYATLANDIRMA Fiyatlandırma AC 10,99₺ / kWh DC-1 DC-2 12,99₺ / kWh - 16,49₺ / kWh Bilgilendirme Fiyatlar DC şarjda 12,99–16,49 TL /kWh, AC şarjda 10,99 TL/kWh bedelleri",
    "powersarj": "AC Şarj Tarifesi Tip 2 Soketler ₺9,90 kWh Kullanımlarınız AC 3.4 kW - 22 kW DC Şarj Tarifesi CCS/SAE Soketler ₺10,90 kWh Kullanımlarınız",
    "wat": "WAT Mobilite AC Tarife AC: 9,99 - 10,99 ₺/kWh WAT Mobilite DC Tarife DC: 11,99 - 14,49 ₺/kWh İndirimli Tarifeler Lokasyon Tarife (₺/kWh) 01 Burda AVM Adana Seyhan DC 11,99 41 Burda AVM",
    "tora": "SOKET FİYAT/BİRİM AC Soket Tarifesi 9.99 TL/kWh KDV dahil DC Soket Tarifesi 13.49 TL/kWh KDV dahil",
    "enyakit": "Tamamı DC hızlı şarj cihazlarından oluşan ağımızda, 14,90 TL/kWh fiyatla hızlı istasyonlarda 10,90 TL/kWh kampanyalı fiyat",
    "lumicle": "Güncel Fiyatlar AC Şarj Tarifesi 9.99 ₺/kWh KDV Dahil Güncel Fiyatlar DC Şarj Tarifesi 13.49 ₺/kWh KDV Dahil",
    "otojet": "DC Tarife ₺ 15.49 /kWh (KDV Dahil) AC Tarife ₺ 10.99 /kWh (KDV Dahil)",
    "rst": "AC Şarj (22kW) 5,90 ₺ / kWh 22 kW'a kadar DC Hızlı Şarj (120kW) 13,99 ₺ / kWh 120 kW'a kadar",
}
TODAY = datetime.date(2026, 12, 29)


def book(op_id):
    data = json.loads(up.PRICES.read_text("utf-8"))
    data["operators"] = [o for o in data["operators"] if o["id"] == op_id]
    return data


class UpdatePrices(unittest.TestCase):
    def test_every_pattern_has_an_operator(self):
        ids = {o["id"] for o in json.loads(up.PRICES.read_text("utf-8"))["operators"]}
        self.assertLessEqual(set(up.PATTERNS), ids)

    def test_real_pages(self):
        expected = {
            "otopriz": "AC 7.92–9.90 TRY, DC 9.73–13.90 TRY",
            "trugo": "AC 9.95 TRY, DC 12.00–14.98 TRY",
            "zes": "AC 10.99 TRY, DC 12.99–16.49 TRY",
            "powersarj": "AC 9.90 TRY, DC 10.90 TRY",
            "wat": "AC 9.99–10.99 TRY, DC 11.99–14.49 TRY",
            "tora": "AC 9.99 TRY, DC 13.49 TRY",
            "enyakit": "DC 14.90 TRY",
            "lumicle": "AC 9.99 TRY, DC 13.49 TRY",
            "otojet": "AC 10.99 TRY, DC 15.49 TRY",
            "rst": "AC 5.90 TRY, DC 13.99 TRY",
        }
        for op_id, page in PAGES.items():
            with self.subTest(op_id):
                data = book(op_id)
                for kind in ("ac", "dc"):  # only the page can give the answer
                    data["operators"][0].pop(kind, None)
                _, _, problems = up.update(data, TODAY, lambda _: page)
                self.assertEqual(problems, [])
                self.assertEqual(up.show(data["operators"][0]), expected[op_id])
                self.assertEqual(data["updated"], "2026-12-29")

    def kept(self, page):
        data = book("lumicle")
        before = copy.deepcopy(data)
        read, changes, problems = up.update(data, TODAY, page)
        self.assertEqual(read, [])
        self.assertEqual(data, before)
        self.assertEqual(changes, [])
        self.assertEqual(len(problems), 1)
        return problems[0]

    def test_last_price_stays_when_unclear(self):
        page = PAGES["lumicle"]
        self.assertIn("bulunamadı", self.kept(lambda _: "yeni tasarım"))
        self.assertIn("çok değişti", self.kept(lambda _: page.replace("13.49", "31.49")))
        self.assertIn(
            "birden fazla", self.kept(lambda _: page + " DC Şarj Tarifesi 12.00 ₺/kWh")
        )

        def down(_):
            raise TimeoutError

        self.assertIn("ulaşılamadı", self.kept(down))

    def test_normal_change_is_taken(self):
        data = book("lumicle")
        data["operators"][0].pop("previous", None)
        data["operators"][0]["dc"] = [{"min": 13.49, "max": 13.49}]
        page = PAGES["lumicle"].replace("13.49", "14.25")
        _, changes, problems = up.update(data, TODAY, lambda _: page)
        self.assertEqual(problems, [])
        self.assertEqual(len(changes), 1)
        op = data["operators"][0]
        self.assertEqual(op["dc"], [{"min": 14.25, "max": 14.25}])
        replaced = {"min": 13.49, "max": 13.49, "until": "2026-12-29"}
        self.assertEqual(op["previous"], {"dc": replaced})

        # The next check finds the same price: the last change stays on record.
        later = datetime.date(2027, 1, 5)
        up.update(data, later, lambda _: page)
        self.assertEqual(op["previous"], {"dc": replaced})
        self.assertEqual(op["checked"], "2027-01-05")

    def test_old_manual_price_is_reported(self):
        data = book("elex")
        self.assertEqual(up.update(data, TODAY, None), ([], [], []))
        later = datetime.date(2027, 6, 1)
        self.assertIn("elle güncellenen", up.update(data, later, None)[2][0])


if __name__ == "__main__":
    unittest.main()
