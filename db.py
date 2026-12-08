"""Veritabanı bağlantısı ve şema (SQLite)."""
import os
import sqlite3

from flask import g

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "muhasebe.db")

SCHEMA = """
PRAGMA foreign_keys = ON;

-- Cari hesaplar (müşteri / tedarikçi)
CREATE TABLE IF NOT EXISTS cari (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kod         TEXT UNIQUE NOT NULL,
    unvan       TEXT NOT NULL,
    tip         TEXT NOT NULL DEFAULT 'MUSTERI',   -- MUSTERI | TEDARIKCI | HER_IKISI
    vergi_dairesi TEXT,
    vergi_no    TEXT,
    telefon     TEXT,
    eposta      TEXT,
    adres       TEXT,
    olusturma   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Stok kartları
CREATE TABLE IF NOT EXISTS stok (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kod         TEXT UNIQUE NOT NULL,
    ad          TEXT NOT NULL,
    birim       TEXT NOT NULL DEFAULT 'ADET',
    kdv_orani   REAL NOT NULL DEFAULT 20,
    alis_fiyati REAL NOT NULL DEFAULT 0,
    satis_fiyati REAL NOT NULL DEFAULT 0,
    kritik_seviye REAL NOT NULL DEFAULT 0,
    barkod      TEXT,
    grup        TEXT
);

-- Kasa ve banka hesapları
CREATE TABLE IF NOT EXISTS kasa (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ad          TEXT NOT NULL,
    tip         TEXT NOT NULL DEFAULT 'KASA',      -- KASA | BANKA
    iban        TEXT
);

-- Faturalar
CREATE TABLE IF NOT EXISTS fatura (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    no          TEXT UNIQUE NOT NULL,
    tip         TEXT NOT NULL,                     -- SATIS | ALIS | SATIS_IADE | ALIS_IADE
    tarih       TEXT NOT NULL,
    vade        TEXT,
    cari_id     INTEGER NOT NULL REFERENCES cari(id),
    aciklama    TEXT,
    ara_toplam  REAL NOT NULL DEFAULT 0,
    iskonto     REAL NOT NULL DEFAULT 0,
    kdv_toplam  REAL NOT NULL DEFAULT 0,
    genel_toplam REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS fatura_kalem (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    fatura_id   INTEGER NOT NULL REFERENCES fatura(id) ON DELETE CASCADE,
    stok_id     INTEGER NOT NULL REFERENCES stok(id),
    miktar      REAL NOT NULL,
    birim_fiyat REAL NOT NULL,
    iskonto_orani REAL NOT NULL DEFAULT 0,
    kdv_orani   REAL NOT NULL,
    tutar       REAL NOT NULL,                     -- iskonto sonrası, KDV hariç
    kdv_tutari  REAL NOT NULL
);

-- Stok hareketleri (fatura, sayım, fire, manuel giriş/çıkış)
CREATE TABLE IF NOT EXISTS stok_hareket (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    stok_id     INTEGER NOT NULL REFERENCES stok(id),
    tarih       TEXT NOT NULL,
    giris       REAL NOT NULL DEFAULT 0,
    cikis       REAL NOT NULL DEFAULT 0,
    birim_fiyat REAL NOT NULL DEFAULT 0,
    kaynak      TEXT NOT NULL,                     -- FATURA | SAYIM | FIRE | MANUEL
    fatura_id   INTEGER REFERENCES fatura(id) ON DELETE CASCADE,
    aciklama    TEXT
);

-- Kasa / banka hareketleri
CREATE TABLE IF NOT EXISTS kasa_hareket (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kasa_id     INTEGER NOT NULL REFERENCES kasa(id),
    tarih       TEXT NOT NULL,
    giris       REAL NOT NULL DEFAULT 0,
    cikis       REAL NOT NULL DEFAULT 0,
    tip         TEXT NOT NULL,                     -- TAHSILAT | TEDIYE | MASRAF | GELIR
    cari_id     INTEGER REFERENCES cari(id),
    aciklama    TEXT
);

-- Cari hareketler (borç: cari bize borçlanır, alacak: biz cariye borçlanırız)
CREATE TABLE IF NOT EXISTS cari_hareket (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    cari_id     INTEGER NOT NULL REFERENCES cari(id),
    tarih       TEXT NOT NULL,
    borc        REAL NOT NULL DEFAULT 0,
    alacak      REAL NOT NULL DEFAULT 0,
    evrak_tip   TEXT NOT NULL,                     -- FATURA | TAHSILAT | TEDIYE | ACILIS
    fatura_id   INTEGER REFERENCES fatura(id) ON DELETE CASCADE,
    kasa_hareket_id INTEGER REFERENCES kasa_hareket(id) ON DELETE CASCADE,
    aciklama    TEXT
);

CREATE INDEX IF NOT EXISTS ix_stok_hareket_stok ON stok_hareket(stok_id);
CREATE INDEX IF NOT EXISTS ix_cari_hareket_cari ON cari_hareket(cari_id);
CREATE INDEX IF NOT EXISTS ix_kasa_hareket_kasa ON kasa_hareket(kasa_id);
CREATE INDEX IF NOT EXISTS ix_fatura_tarih ON fatura(tarih);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    con = sqlite3.connect(DB_PATH)
    con.executescript(SCHEMA)
    if con.execute("SELECT COUNT(*) FROM kasa").fetchone()[0] == 0:
        con.execute("INSERT INTO kasa (ad, tip) VALUES ('Merkez Kasa', 'KASA')")
    con.commit()
    con.close()


def query(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows
