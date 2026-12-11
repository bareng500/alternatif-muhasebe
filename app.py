"""Alternatif Muhasebe - cari, stok, fatura, kasa/banka ve raporlar."""
import csv
import io
import secrets
import sqlite3
from datetime import date

from flask import (Flask, Response, abort, flash, redirect, render_template,
                   request, url_for)

from db import close_db, get_db, init_db, query

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)
app.teardown_appcontext(close_db)
init_db()

# Fatura tipine göre stok ve cari yönleri
FATURA_TIPLERI = {
    "SATIS":      {"ad": "Satış Faturası",       "onek": "SF", "stok": "cikis", "cari": "borc"},
    "ALIS":       {"ad": "Alış Faturası",        "onek": "AF", "stok": "giris", "cari": "alacak"},
    "SATIS_IADE": {"ad": "Satış İade Faturası",  "onek": "SI", "stok": "giris", "cari": "alacak"},
    "ALIS_IADE":  {"ad": "Alış İade Faturası",   "onek": "AI", "stok": "cikis", "cari": "borc"},
}

# Kasa hareket tipine göre yönler (cari None ise cariye işlenmez)
KASA_TIPLERI = {
    "TAHSILAT": {"ad": "Tahsilat (müşteriden)", "kasa": "giris", "cari": "alacak"},
    "TEDIYE":   {"ad": "Tediye (tedarikçiye)",  "kasa": "cikis", "cari": "borc"},
    "GELIR":    {"ad": "Diğer Gelir",           "kasa": "giris", "cari": None},
    "MASRAF":   {"ad": "Masraf",                "kasa": "cikis", "cari": None},
}

CARI_ALANLARI = [
    ("kod", "Cari Kodu", "text", None, True),
    ("unvan", "Ünvan", "text", None, True),
    ("tip", "Tip", "select", [("MUSTERI", "Müşteri"), ("TEDARIKCI", "Tedarikçi"), ("HER_IKISI", "Müşteri + Tedarikçi")], True),
    ("vergi_dairesi", "Vergi Dairesi", "text", None, False),
    ("vergi_no", "Vergi / TC No", "text", None, False),
    ("telefon", "Telefon", "text", None, False),
    ("eposta", "E-posta", "email", None, False),
    ("adres", "Adres", "textarea", None, False),
]

STOK_ALANLARI = [
    ("kod", "Stok Kodu", "text", None, True),
    ("ad", "Stok Adı", "text", None, True),
    ("birim", "Birim", "select", [(b, b) for b in ("ADET", "KG", "LT", "MT", "M2", "KOLI", "PAKET")], True),
    ("kdv_orani", "KDV %", "select", [("20", "20"), ("10", "10"), ("1", "1"), ("0", "0")], True),
    ("alis_fiyati", "Alış Fiyatı", "number", None, False),
    ("satis_fiyati", "Satış Fiyatı", "number", None, False),
    ("kritik_seviye", "Kritik Stok Seviyesi", "number", None, False),
    ("barkod", "Barkod", "text", None, False),
    ("grup", "Stok Grubu", "text", None, False),
]

KASA_ALANLARI = [
    ("ad", "Hesap Adı", "text", None, True),
    ("tip", "Tip", "select", [("KASA", "Kasa"), ("BANKA", "Banka")], True),
    ("iban", "IBAN", "text", None, False),
]

SAYISAL = {"kdv_orani", "alis_fiyati", "satis_fiyati", "kritik_seviye"}


# ---------------------------------------------------------------- yardımcılar

@app.template_filter("para")
def para(deger):
    deger = deger or 0
    s = f"{deger:,.2f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


@app.template_filter("miktar")
def miktar_fmt(deger):
    deger = deger or 0
    return f"{deger:,.3f}".rstrip("0").rstrip(".").replace(",", "X").replace(".", ",").replace("X", ".") or "0"


def sayi(deger, varsayilan=0.0):
    try:
        return float(str(deger).replace(",", "."))
    except (TypeError, ValueError):
        return varsayilan


def bugun():
    return date.today().isoformat()


def formdan_al(alanlar):
    veri = {}
    for ad, etiket, _tip, _sec, zorunlu in alanlar:
        deger = (request.form.get(ad) or "").strip()
        if zorunlu and not deger:
            raise ValueError(f"'{etiket}' alanı zorunludur.")
        veri[ad] = sayi(deger) if ad in SAYISAL else deger
    return veri


def kayit_kaydet(tablo, alanlar, kayit_id=None):
    veri = formdan_al(alanlar)
    db = get_db()
    if kayit_id:
        set_kisim = ", ".join(f"{k} = ?" for k in veri)
        db.execute(f"UPDATE {tablo} SET {set_kisim} WHERE id = ?", (*veri.values(), kayit_id))
    else:
        kolonlar = ", ".join(veri)
        yer = ", ".join("?" for _ in veri)
        cur = db.execute(f"INSERT INTO {tablo} ({kolonlar}) VALUES ({yer})", tuple(veri.values()))
        kayit_id = cur.lastrowid
    db.commit()
    return kayit_id


def form_sayfasi(baslik, alanlar, kayit, geri_url):
    return render_template("form.html", baslik=baslik, alanlar=alanlar, kayit=kayit or {}, geri_url=geri_url)


def stok_miktari(stok_id):
    r = query("SELECT COALESCE(SUM(giris - cikis), 0) AS m FROM stok_hareket WHERE stok_id = ?", (stok_id,), one=True)
    return r["m"]


def cari_bakiye(cari_id):
    r = query("SELECT COALESCE(SUM(borc - alacak), 0) AS b FROM cari_hareket WHERE cari_id = ?", (cari_id,), one=True)
    return r["b"]


def csv_yanit(dosya_adi, basliklar, satirlar):
    buf = io.StringIO()
    buf.write("﻿")  # Excel'de Türkçe karakterler için BOM
    w = csv.writer(buf, delimiter=";")
    w.writerow(basliklar)
    w.writerows(satirlar)
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={dosya_adi}"})


@app.context_processor
def genel_degiskenler():
    return {"FATURA_TIPLERI": FATURA_TIPLERI, "KASA_TIPLERI": KASA_TIPLERI}


# ------------------------------------------------------------------ ana sayfa

@app.route("/")
def anasayfa():
    ozet = {
        "kasa": query("SELECT COALESCE(SUM(giris - cikis), 0) AS t FROM kasa_hareket", one=True)["t"],
        "alacak": query("""SELECT COALESCE(SUM(b), 0) AS t FROM (
                             SELECT SUM(borc - alacak) AS b FROM cari_hareket GROUP BY cari_id HAVING b > 0)""", one=True)["t"],
        "borc": query("""SELECT COALESCE(-SUM(b), 0) AS t FROM (
                           SELECT SUM(borc - alacak) AS b FROM cari_hareket GROUP BY cari_id HAVING b < 0)""", one=True)["t"],
        "stok_degeri": query("""SELECT COALESCE(SUM(m * s.alis_fiyati), 0) AS t FROM stok s
                                JOIN (SELECT stok_id, SUM(giris - cikis) AS m FROM stok_hareket GROUP BY stok_id) h
                                ON h.stok_id = s.id WHERE m > 0""", one=True)["t"],
        "ay_satis": query("""SELECT COALESCE(SUM(CASE tip WHEN 'SATIS' THEN genel_toplam WHEN 'SATIS_IADE' THEN -genel_toplam ELSE 0 END), 0) AS t
                             FROM fatura WHERE substr(tarih, 1, 7) = substr(date('now','localtime'), 1, 7)""", one=True)["t"],
        "ay_alis": query("""SELECT COALESCE(SUM(CASE tip WHEN 'ALIS' THEN genel_toplam WHEN 'ALIS_IADE' THEN -genel_toplam ELSE 0 END), 0) AS t
                            FROM fatura WHERE substr(tarih, 1, 7) = substr(date('now','localtime'), 1, 7)""", one=True)["t"],
    }
    kritik = query("""SELECT s.*, COALESCE(SUM(h.giris - h.cikis), 0) AS miktar FROM stok s
                      LEFT JOIN stok_hareket h ON h.stok_id = s.id
                      GROUP BY s.id HAVING s.kritik_seviye > 0 AND miktar <= s.kritik_seviye
                      ORDER BY s.ad LIMIT 20""")
    son_faturalar = query("""SELECT f.*, c.unvan FROM fatura f JOIN cari c ON c.id = f.cari_id
                             ORDER BY f.tarih DESC, f.id DESC LIMIT 10""")
    return render_template("anasayfa.html", ozet=ozet, kritik=kritik, son_faturalar=son_faturalar)


# --------------------------------------------------------------------- cariler

@app.route("/cariler")
def cariler():
    ara = request.args.get("ara", "").strip()
    sql = """SELECT c.*, COALESCE(SUM(h.borc), 0) AS borc, COALESCE(SUM(h.alacak), 0) AS alacak,
                    COALESCE(SUM(h.borc - h.alacak), 0) AS bakiye
             FROM cari c LEFT JOIN cari_hareket h ON h.cari_id = c.id"""
    args = ()
    if ara:
        sql += " WHERE c.kod LIKE ? OR c.unvan LIKE ? OR c.vergi_no LIKE ?"
        args = (f"%{ara}%",) * 3
    sql += " GROUP BY c.id ORDER BY c.unvan"
    liste = query(sql, args)
    if request.args.get("csv"):
        return csv_yanit("cariler.csv", ["Kod", "Ünvan", "Tip", "Vergi No", "Telefon", "Borç", "Alacak", "Bakiye"],
                         [[c["kod"], c["unvan"], c["tip"], c["vergi_no"], c["telefon"],
                           c["borc"], c["alacak"], c["bakiye"]] for c in liste])
    return render_template("cariler.html", cariler=liste, ara=ara)


@app.route("/cari/yeni", methods=["GET", "POST"])
@app.route("/cari/<int:cari_id>/duzenle", methods=["GET", "POST"])
def cari_form(cari_id=None):
    kayit = query("SELECT * FROM cari WHERE id = ?", (cari_id,), one=True) if cari_id else None
    if cari_id and not kayit:
        abort(404)
    if request.method == "POST":
        try:
            yeni_id = kayit_kaydet("cari", CARI_ALANLARI, cari_id)
            acilis = sayi(request.form.get("acilis_bakiye"))
            if not cari_id and acilis:
                get_db().execute(
                    "INSERT INTO cari_hareket (cari_id, tarih, borc, alacak, evrak_tip, aciklama) VALUES (?, ?, ?, ?, 'ACILIS', 'Açılış bakiyesi')",
                    (yeni_id, bugun(), max(acilis, 0), max(-acilis, 0)))
                get_db().commit()
            flash("Cari kaydedildi.", "success")
            return redirect(url_for("cari_detay", cari_id=yeni_id))
        except (ValueError, sqlite3.IntegrityError) as e:
            flash(f"Kaydedilemedi: {e}", "danger")
            kayit = request.form
    return render_template("form.html", baslik="Cari Kartı", alanlar=CARI_ALANLARI, kayit=kayit or {},
                           geri_url=url_for("cariler"), acilis=not cari_id)


@app.route("/cari/<int:cari_id>")
def cari_detay(cari_id):
    cari = query("SELECT * FROM cari WHERE id = ?", (cari_id,), one=True) or abort(404)
    hareketler = query("""SELECT h.*, f.no AS fatura_no FROM cari_hareket h
                          LEFT JOIN fatura f ON f.id = h.fatura_id
                          WHERE h.cari_id = ? ORDER BY h.tarih, h.id""", (cari_id,))
    bakiye, ekstre = 0, []
    for h in hareketler:
        bakiye += h["borc"] - h["alacak"]
        ekstre.append({**dict(h), "bakiye": bakiye})
    return render_template("cari_detay.html", cari=cari, ekstre=ekstre, bakiye=bakiye)


@app.route("/cari/<int:cari_id>/sil", methods=["POST"])
def cari_sil(cari_id):
    try:
        get_db().execute("DELETE FROM cari WHERE id = ?", (cari_id,))
        get_db().commit()
        flash("Cari silindi.", "success")
    except sqlite3.IntegrityError:
        get_db().rollback()
        flash("Bu cariye ait hareketler var, önce hareketleri silin.", "danger")
        return redirect(url_for("cari_detay", cari_id=cari_id))
    return redirect(url_for("cariler"))


# ---------------------------------------------------------------------- stoklar

@app.route("/stoklar")
def stoklar():
    ara = request.args.get("ara", "").strip()
    sql = """SELECT s.*, COALESCE(SUM(h.giris), 0) AS giris, COALESCE(SUM(h.cikis), 0) AS cikis,
                    COALESCE(SUM(h.giris - h.cikis), 0) AS miktar
             FROM stok s LEFT JOIN stok_hareket h ON h.stok_id = s.id"""
    args = ()
    if ara:
        sql += " WHERE s.kod LIKE ? OR s.ad LIKE ? OR s.barkod LIKE ? OR s.grup LIKE ?"
        args = (f"%{ara}%",) * 4
    sql += " GROUP BY s.id ORDER BY s.ad"
    liste = query(sql, args)
    if request.args.get("csv"):
        return csv_yanit("stoklar.csv", ["Kod", "Ad", "Birim", "Grup", "Giriş", "Çıkış", "Miktar", "Alış", "Satış"],
                         [[s["kod"], s["ad"], s["birim"], s["grup"], s["giris"], s["cikis"], s["miktar"],
                           s["alis_fiyati"], s["satis_fiyati"]] for s in liste])
    return render_template("stoklar.html", stoklar=liste, ara=ara)


@app.route("/stok/yeni", methods=["GET", "POST"])
@app.route("/stok/<int:stok_id>/duzenle", methods=["GET", "POST"])
def stok_form(stok_id=None):
    kayit = query("SELECT * FROM stok WHERE id = ?", (stok_id,), one=True) if stok_id else None
    if stok_id and not kayit:
        abort(404)
    if request.method == "POST":
        try:
            yeni_id = kayit_kaydet("stok", STOK_ALANLARI, stok_id)
            flash("Stok kartı kaydedildi.", "success")
            return redirect(url_for("stok_detay", stok_id=yeni_id))
        except (ValueError, sqlite3.IntegrityError) as e:
            flash(f"Kaydedilemedi: {e}", "danger")
            kayit = request.form
    return form_sayfasi("Stok Kartı", STOK_ALANLARI, kayit, url_for("stoklar"))


@app.route("/stok/<int:stok_id>")
def stok_detay(stok_id):
    stok = query("SELECT * FROM stok WHERE id = ?", (stok_id,), one=True) or abort(404)
    hareketler = query("""SELECT h.*, f.no AS fatura_no, c.unvan FROM stok_hareket h
                          LEFT JOIN fatura f ON f.id = h.fatura_id
                          LEFT JOIN cari c ON c.id = f.cari_id
                          WHERE h.stok_id = ? ORDER BY h.tarih, h.id""", (stok_id,))
    kalan, liste = 0, []
    for h in hareketler:
        kalan += h["giris"] - h["cikis"]
        liste.append({**dict(h), "kalan": kalan})
    return render_template("stok_detay.html", stok=stok, hareketler=liste, miktar=kalan)


@app.route("/stok/<int:stok_id>/sil", methods=["POST"])
def stok_sil(stok_id):
    try:
        get_db().execute("DELETE FROM stok WHERE id = ?", (stok_id,))
        get_db().commit()
        flash("Stok kartı silindi.", "success")
    except sqlite3.IntegrityError:
        get_db().rollback()
        flash("Bu stoğa ait hareketler var, silinemez.", "danger")
        return redirect(url_for("stok_detay", stok_id=stok_id))
    return redirect(url_for("stoklar"))


@app.route("/stok/fis", methods=["GET", "POST"])
def stok_fis():
    """Sayım, fire ve manuel giriş/çıkış fişi."""
    if request.method == "POST":
        stok_id = request.form.get("stok_id", type=int)
        tur = request.form.get("tur", "")
        mik = sayi(request.form.get("miktar"), None)
        hata = None
        if not stok_id or not query("SELECT 1 FROM stok WHERE id = ?", (stok_id,), one=True):
            hata = "Geçerli bir stok seçilmelidir."
        elif tur not in ("GIRIS", "CIKIS", "FIRE", "SAYIM"):
            hata = "Geçersiz fiş türü."
        elif mik is None or mik < 0 or (tur != "SAYIM" and mik == 0):
            # Negatif miktar, fire/çıkışı girişe çevirirdi; sayımda 0 geçerlidir (stok tükendi).
            hata = "Miktar sayım için 0 veya daha büyük, diğer fişler için 0'dan büyük olmalıdır."
        if hata:
            flash(hata, "danger")
            return redirect(url_for("stok_fis", stok_id=stok_id))
        tarih = request.form.get("tarih") or bugun()
        aciklama = request.form.get("aciklama", "")
        if tur == "SAYIM":
            fark = mik - stok_miktari(stok_id)
            giris, cikis = max(fark, 0), max(-fark, 0)
            aciklama = aciklama or f"Sayım: {mik}"
        elif tur == "FIRE":
            giris, cikis = 0, mik
        elif tur == "GIRIS":
            giris, cikis, tur = mik, 0, "MANUEL"
        else:
            giris, cikis, tur = 0, mik, "MANUEL"
        if giris or cikis:
            get_db().execute(
                "INSERT INTO stok_hareket (stok_id, tarih, giris, cikis, kaynak, aciklama) VALUES (?, ?, ?, ?, ?, ?)",
                (stok_id, tarih, giris, cikis, tur, aciklama))
            get_db().commit()
            flash("Stok fişi işlendi.", "success")
        else:
            flash("Stok miktarında değişiklik yok.", "info")
        return redirect(url_for("stok_detay", stok_id=stok_id))
    return render_template("stok_fis.html", stoklar=query("SELECT id, kod, ad FROM stok ORDER BY ad"),
                           secili=request.args.get("stok_id", type=int), bugun=bugun())


@app.route("/stok/hareket/<int:hareket_id>/sil", methods=["POST"])
def stok_hareket_sil(hareket_id):
    h = query("SELECT * FROM stok_hareket WHERE id = ?", (hareket_id,), one=True) or abort(404)
    if h["fatura_id"]:
        flash("Fatura kaynaklı hareketler faturadan silinmelidir.", "danger")
    else:
        get_db().execute("DELETE FROM stok_hareket WHERE id = ?", (hareket_id,))
        get_db().commit()
        flash("Hareket silindi.", "success")
    return redirect(url_for("stok_detay", stok_id=h["stok_id"]))


# -------------------------------------------------------------------- faturalar

@app.route("/faturalar")
def faturalar():
    tip = request.args.get("tip", "")
    bas = request.args.get("bas", "")
    bit = request.args.get("bit", "")
    sql = "SELECT f.*, c.unvan FROM fatura f JOIN cari c ON c.id = f.cari_id WHERE 1=1"
    args = []
    if tip:
        sql += " AND f.tip = ?"
        args.append(tip)
    if bas:
        sql += " AND f.tarih >= ?"
        args.append(bas)
    if bit:
        sql += " AND f.tarih <= ?"
        args.append(bit)
    sql += " ORDER BY f.tarih DESC, f.id DESC"
    liste = query(sql, args)
    if request.args.get("csv"):
        return csv_yanit("faturalar.csv", ["No", "Tip", "Tarih", "Cari", "Ara Toplam", "KDV", "Genel Toplam"],
                         [[f["no"], f["tip"], f["tarih"], f["unvan"], f["ara_toplam"], f["kdv_toplam"],
                           f["genel_toplam"]] for f in liste])
    return render_template("faturalar.html", faturalar=liste, tip=tip, bas=bas, bit=bit)


def sonraki_fatura_no(tip):
    onek = FATURA_TIPLERI[tip]["onek"] + str(date.today().year)
    son = query("SELECT no FROM fatura WHERE no LIKE ? ORDER BY no DESC LIMIT 1", (onek + "%",), one=True)
    sira = int(son["no"][len(onek):]) + 1 if son and son["no"][len(onek):].isdigit() else 1
    return f"{onek}{sira:06d}"


@app.route("/fatura/yeni", methods=["GET", "POST"])
def fatura_yeni():
    tip = request.values.get("tip", "SATIS")
    if tip not in FATURA_TIPLERI:
        abort(400)
    ayar = FATURA_TIPLERI[tip]

    if request.method == "POST":
        db = get_db()
        try:
            cari_id = int(request.form["cari_id"])
            tarih = request.form.get("tarih") or bugun()
            kalemler = []
            for sid, mik, fiyat, isk, kdv in zip(request.form.getlist("stok_id"), request.form.getlist("miktar"),
                                                 request.form.getlist("birim_fiyat"), request.form.getlist("iskonto"),
                                                 request.form.getlist("kdv")):
                if not sid or sayi(mik) <= 0:
                    continue
                mik, fiyat, isk, kdv = sayi(mik), sayi(fiyat), sayi(isk), sayi(kdv)
                if fiyat < 0:
                    raise ValueError("Birim fiyat negatif olamaz.")
                if not 0 <= isk <= 100:
                    raise ValueError("İskonto oranı 0 ile 100 arasında olmalıdır.")
                if kdv < 0:
                    raise ValueError("KDV oranı negatif olamaz.")
                brut = mik * fiyat
                tutar = round(brut * (1 - isk / 100), 2)
                kalemler.append({"stok_id": int(sid), "miktar": mik, "birim_fiyat": fiyat, "iskonto_orani": isk,
                                 "kdv_orani": kdv, "brut": brut, "tutar": tutar,
                                 "kdv_tutari": round(tutar * kdv / 100, 2)})
            if not kalemler:
                raise ValueError("En az bir kalem girilmelidir.")

            ara = round(sum(k["brut"] for k in kalemler), 2)
            net = round(sum(k["tutar"] for k in kalemler), 2)
            kdv_top = round(sum(k["kdv_tutari"] for k in kalemler), 2)
            genel = round(net + kdv_top, 2)
            no = (request.form.get("no") or "").strip() or sonraki_fatura_no(tip)

            cur = db.execute("""INSERT INTO fatura (no, tip, tarih, vade, cari_id, aciklama, ara_toplam, iskonto, kdv_toplam, genel_toplam)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                             (no, tip, tarih, request.form.get("vade") or None, cari_id,
                              request.form.get("aciklama", ""), ara, round(ara - net, 2), kdv_top, genel))
            fid = cur.lastrowid
            for k in kalemler:
                db.execute("""INSERT INTO fatura_kalem (fatura_id, stok_id, miktar, birim_fiyat, iskonto_orani, kdv_orani, tutar, kdv_tutari)
                              VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                           (fid, k["stok_id"], k["miktar"], k["birim_fiyat"], k["iskonto_orani"], k["kdv_orani"],
                            k["tutar"], k["kdv_tutari"]))
                giris = k["miktar"] if ayar["stok"] == "giris" else 0
                cikis = k["miktar"] if ayar["stok"] == "cikis" else 0
                db.execute("""INSERT INTO stok_hareket (stok_id, tarih, giris, cikis, birim_fiyat, kaynak, fatura_id, aciklama)
                              VALUES (?, ?, ?, ?, ?, 'FATURA', ?, ?)""",
                           (k["stok_id"], tarih, giris, cikis, k["birim_fiyat"], fid, f"{ayar['ad']} {no}"))
            borc = genel if ayar["cari"] == "borc" else 0
            alacak = genel if ayar["cari"] == "alacak" else 0
            db.execute("""INSERT INTO cari_hareket (cari_id, tarih, borc, alacak, evrak_tip, fatura_id, aciklama)
                          VALUES (?, ?, ?, ?, 'FATURA', ?, ?)""",
                       (cari_id, tarih, borc, alacak, fid, f"{ayar['ad']} {no}"))
            db.commit()
            flash(f"{ayar['ad']} {no} kaydedildi.", "success")
            return redirect(url_for("fatura_detay", fatura_id=fid))
        except (ValueError, KeyError, sqlite3.IntegrityError) as e:
            db.rollback()
            flash(f"Fatura kaydedilemedi: {e}", "danger")

    return render_template("fatura_form.html", tip=tip, ayar=ayar, no=sonraki_fatura_no(tip), bugun=bugun(),
                           cariler=query("SELECT id, kod, unvan FROM cari ORDER BY unvan"),
                           stoklar=query("SELECT * FROM stok ORDER BY ad"))


@app.route("/fatura/<int:fatura_id>")
def fatura_detay(fatura_id):
    fatura = query("""SELECT f.*, c.unvan, c.kod AS cari_kod, c.vergi_dairesi, c.vergi_no, c.adres
                      FROM fatura f JOIN cari c ON c.id = f.cari_id WHERE f.id = ?""", (fatura_id,), one=True) or abort(404)
    kalemler = query("""SELECT k.*, s.kod, s.ad, s.birim FROM fatura_kalem k JOIN stok s ON s.id = k.stok_id
                        WHERE k.fatura_id = ? ORDER BY k.id""", (fatura_id,))
    return render_template("fatura_detay.html", f=fatura, kalemler=kalemler)


@app.route("/fatura/<int:fatura_id>/sil", methods=["POST"])
def fatura_sil(fatura_id):
    db = get_db()
    db.execute("DELETE FROM fatura WHERE id = ?", (fatura_id,))  # kalem ve hareketler CASCADE ile silinir
    db.commit()
    flash("Fatura ve bağlı hareketleri silindi.", "success")
    return redirect(url_for("faturalar"))


# ------------------------------------------------------------------ kasa/banka

@app.route("/kasalar")
def kasalar():
    liste = query("""SELECT k.*, COALESCE(SUM(h.giris), 0) AS giris, COALESCE(SUM(h.cikis), 0) AS cikis,
                            COALESCE(SUM(h.giris - h.cikis), 0) AS bakiye
                     FROM kasa k LEFT JOIN kasa_hareket h ON h.kasa_id = k.id GROUP BY k.id ORDER BY k.tip, k.ad""")
    return render_template("kasalar.html", kasalar=liste)


@app.route("/kasa/yeni", methods=["GET", "POST"])
@app.route("/kasa/<int:kasa_id>/duzenle", methods=["GET", "POST"])
def kasa_form(kasa_id=None):
    kayit = query("SELECT * FROM kasa WHERE id = ?", (kasa_id,), one=True) if kasa_id else None
    if kasa_id and not kayit:
        abort(404)
    if request.method == "POST":
        try:
            yeni_id = kayit_kaydet("kasa", KASA_ALANLARI, kasa_id)
            flash("Hesap kaydedildi.", "success")
            return redirect(url_for("kasa_detay", kasa_id=yeni_id))
        except ValueError as e:
            flash(str(e), "danger")
            kayit = request.form
    return form_sayfasi("Kasa / Banka Hesabı", KASA_ALANLARI, kayit, url_for("kasalar"))


@app.route("/kasa/<int:kasa_id>")
def kasa_detay(kasa_id):
    kasa = query("SELECT * FROM kasa WHERE id = ?", (kasa_id,), one=True) or abort(404)
    hareketler = query("""SELECT h.*, c.unvan FROM kasa_hareket h LEFT JOIN cari c ON c.id = h.cari_id
                          WHERE h.kasa_id = ? ORDER BY h.tarih, h.id""", (kasa_id,))
    bakiye, liste = 0, []
    for h in hareketler:
        bakiye += h["giris"] - h["cikis"]
        liste.append({**dict(h), "bakiye": bakiye})
    return render_template("kasa_detay.html", kasa=kasa, hareketler=liste, bakiye=bakiye)


@app.route("/kasa/hareket/yeni", methods=["GET", "POST"])
def kasa_hareket_yeni():
    if request.method == "POST":
        db = get_db()
        try:
            tip = request.form["tip"]
            ayar = KASA_TIPLERI[tip]
            kasa_id = int(request.form["kasa_id"])
            tutar = sayi(request.form.get("tutar"))
            if tutar <= 0:
                raise ValueError("Tutar sıfırdan büyük olmalıdır.")
            tarih = request.form.get("tarih") or bugun()
            aciklama = request.form.get("aciklama", "") or ayar["ad"]
            cari_id = request.form.get("cari_id", type=int) if ayar["cari"] else None
            if ayar["cari"] and not cari_id:
                raise ValueError("Bu işlem için cari seçilmelidir.")
            cur = db.execute("""INSERT INTO kasa_hareket (kasa_id, tarih, giris, cikis, tip, cari_id, aciklama)
                                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                             (kasa_id, tarih, tutar if ayar["kasa"] == "giris" else 0,
                              tutar if ayar["kasa"] == "cikis" else 0, tip, cari_id, aciklama))
            if cari_id:
                db.execute("""INSERT INTO cari_hareket (cari_id, tarih, borc, alacak, evrak_tip, kasa_hareket_id, aciklama)
                              VALUES (?, ?, ?, ?, ?, ?, ?)""",
                           (cari_id, tarih, tutar if ayar["cari"] == "borc" else 0,
                            tutar if ayar["cari"] == "alacak" else 0, tip, cur.lastrowid, aciklama))
            db.commit()
            flash("Kasa hareketi kaydedildi.", "success")
            return redirect(url_for("kasa_detay", kasa_id=kasa_id))
        except (ValueError, KeyError) as e:
            db.rollback()
            flash(f"Kaydedilemedi: {e}", "danger")
    return render_template("kasa_hareket_form.html", bugun=bugun(),
                           kasalar=query("SELECT * FROM kasa ORDER BY tip, ad"),
                           cariler=query("SELECT id, kod, unvan FROM cari ORDER BY unvan"),
                           secili_tip=request.args.get("tip", "TAHSILAT"),
                           secili_cari=request.args.get("cari_id", type=int),
                           secili_kasa=request.args.get("kasa_id", type=int))


@app.route("/kasa/hareket/<int:hareket_id>/sil", methods=["POST"])
def kasa_hareket_sil(hareket_id):
    h = query("SELECT * FROM kasa_hareket WHERE id = ?", (hareket_id,), one=True) or abort(404)
    get_db().execute("DELETE FROM kasa_hareket WHERE id = ?", (hareket_id,))  # cari hareketi CASCADE
    get_db().commit()
    flash("Hareket silindi.", "success")
    return redirect(url_for("kasa_detay", kasa_id=h["kasa_id"]))


# --------------------------------------------------------------------- raporlar

@app.route("/rapor/kdv")
def rapor_kdv():
    bas = request.args.get("bas") or date.today().replace(day=1).isoformat()
    bit = request.args.get("bit") or bugun()
    satirlar = query("""SELECT k.kdv_orani,
            SUM(CASE f.tip WHEN 'SATIS' THEN k.tutar WHEN 'SATIS_IADE' THEN -k.tutar ELSE 0 END) AS satis_matrah,
            SUM(CASE f.tip WHEN 'SATIS' THEN k.kdv_tutari WHEN 'SATIS_IADE' THEN -k.kdv_tutari ELSE 0 END) AS hesaplanan,
            SUM(CASE f.tip WHEN 'ALIS' THEN k.tutar WHEN 'ALIS_IADE' THEN -k.tutar ELSE 0 END) AS alis_matrah,
            SUM(CASE f.tip WHEN 'ALIS' THEN k.kdv_tutari WHEN 'ALIS_IADE' THEN -k.kdv_tutari ELSE 0 END) AS indirilecek
        FROM fatura_kalem k JOIN fatura f ON f.id = k.fatura_id
        WHERE f.tarih BETWEEN ? AND ? GROUP BY k.kdv_orani ORDER BY k.kdv_orani DESC""", (bas, bit))
    hesaplanan = sum(s["hesaplanan"] or 0 for s in satirlar)
    indirilecek = sum(s["indirilecek"] or 0 for s in satirlar)
    return render_template("rapor_kdv.html", satirlar=satirlar, bas=bas, bit=bit,
                           hesaplanan=hesaplanan, indirilecek=indirilecek)


@app.route("/rapor/cari-bakiye")
def rapor_cari_bakiye():
    satirlar = query("""SELECT c.id, c.kod, c.unvan, c.tip, SUM(h.borc) AS borc, SUM(h.alacak) AS alacak,
                               SUM(h.borc - h.alacak) AS bakiye
                        FROM cari c JOIN cari_hareket h ON h.cari_id = c.id
                        GROUP BY c.id HAVING ABS(bakiye) > 0.005 ORDER BY bakiye DESC""")
    return render_template("rapor_cari_bakiye.html", satirlar=satirlar)


@app.route("/rapor/kar-zarar")
def rapor_kar_zarar():
    """Basit brüt kâr: satış tutarı - (satılan miktar x ortalama alış maliyeti)."""
    bas = request.args.get("bas") or date.today().replace(month=1, day=1).isoformat()
    bit = request.args.get("bit") or bugun()
    satirlar = query("""
        WITH maliyet AS (
            SELECT stok_id, SUM(miktar * birim_fiyat * (1 - iskonto_orani / 100.0)) / NULLIF(SUM(miktar), 0) AS ort
            FROM fatura_kalem k JOIN fatura f ON f.id = k.fatura_id WHERE f.tip = 'ALIS' GROUP BY stok_id),
        satis AS (
            SELECT k.stok_id,
                   SUM(CASE f.tip WHEN 'SATIS' THEN k.miktar ELSE -k.miktar END) AS miktar,
                   SUM(CASE f.tip WHEN 'SATIS' THEN k.tutar ELSE -k.tutar END) AS ciro
            FROM fatura_kalem k JOIN fatura f ON f.id = k.fatura_id
            WHERE f.tip IN ('SATIS', 'SATIS_IADE') AND f.tarih BETWEEN ? AND ? GROUP BY k.stok_id)
        SELECT s.kod, s.ad, sa.miktar, sa.ciro,
               sa.miktar * COALESCE(m.ort, s.alis_fiyati) AS maliyet,
               sa.ciro - sa.miktar * COALESCE(m.ort, s.alis_fiyati) AS kar
        FROM satis sa JOIN stok s ON s.id = sa.stok_id LEFT JOIN maliyet m ON m.stok_id = sa.stok_id
        ORDER BY kar DESC""", (bas, bit))
    masraf = query("""SELECT COALESCE(SUM(cikis), 0) AS t FROM kasa_hareket
                      WHERE tip = 'MASRAF' AND tarih BETWEEN ? AND ?""", (bas, bit), one=True)["t"]
    gelir = query("""SELECT COALESCE(SUM(giris), 0) AS t FROM kasa_hareket
                     WHERE tip = 'GELIR' AND tarih BETWEEN ? AND ?""", (bas, bit), one=True)["t"]
    brut = sum(s["kar"] or 0 for s in satirlar)
    return render_template("rapor_kar_zarar.html", satirlar=satirlar, bas=bas, bit=bit,
                           brut=brut, masraf=masraf, gelir=gelir, net=brut + gelir - masraf)


if __name__ == "__main__":
    app.run(debug=False, port=5000)
