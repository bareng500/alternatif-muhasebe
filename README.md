# Alternatif Muhasebe

KOBİ'ler için açık kaynak, hafif bir **ön muhasebe ve stok takip** uygulaması.
Python (Flask) + SQLite ile çalışır, kurulum gerektiren bir veritabanı sunucusu yoktur. Tarayıcıdan kullanılır.

## Özellikler

**Cari Hesaplar**
- Müşteri / tedarikçi kartları (vergi dairesi, vergi no, iletişim, adres)
- Açılış bakiyesi
- Yürüyen bakiyeli cari hesap ekstresi (yazdırılabilir)
- Arama, CSV (Excel) dışa aktarma

**Stok**
- Stok kartları (birim, KDV oranı, alış/satış fiyatı, barkod, grup, kritik seviye)
- Stok hareketleri: fatura kaynaklı giriş/çıkış, manuel giriş/çıkış, fire, sayım fişi
- Anlık stok miktarı, kritik stok uyarıları
- CSV dışa aktarma

**Faturalar**
- Satış, alış, satış iade ve alış iade faturaları
- Çok kalemli fatura, satır bazında iskonto ve KDV
- Otomatik fatura numarası (ör. `SF2026000001`)
- Fatura kaydedildiğinde stok ve cari hareketleri otomatik oluşur, silindiğinde birlikte silinir
- Yazdırılabilir fatura görünümü, tarih/tip filtresi, CSV

**Kasa / Banka**
- Birden fazla kasa ve banka hesabı
- Tahsilat (müşteriden), tediye (tedarikçiye), diğer gelir, masraf
- Tahsilat/tediye işlemleri cari hesaba otomatik işlenir

**Raporlar**
- Gösterge paneli: kasa/banka toplamı, toplam alacak/borç, stok değeri, aylık alış/satış
- KDV raporu (hesaplanan / indirilecek / ödenecek-devreden KDV, orana göre)
- Cari bakiye listesi
- Kâr / zarar: ürün bazında brüt kâr (ortalama alış maliyeti) + gelir/masraf

## Kurulum

Python 3.9 veya üstü gerekir.

```bash
git clone https://github.com/bareng500/alternatif-muhasebe.git
cd alternatif-muhasebe
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Tarayıcıda `http://localhost:5000` adresini açın. Veritabanı (`muhasebe.db`) ilk çalıştırmada uygulama klasöründe otomatik oluşturulur. Yedek almak için bu dosyayı kopyalamanız yeterlidir.

## Muhasebe mantığı

| İşlem | Stok | Cari |
|---|---|---|
| Satış faturası | Çıkış | Borç (müşteri bize borçlanır) |
| Alış faturası | Giriş | Alacak (biz tedarikçiye borçlanırız) |
| Satış iade | Giriş | Alacak |
| Alış iade | Çıkış | Borç |
| Tahsilat | — | Alacak (kasa giriş) |
| Tediye | — | Borç (kasa çıkış) |

Cari bakiye = Borç − Alacak. Pozitif bakiye müşterinin bize borcunu, negatif bakiye bizim cariye borcumuzu gösterir.

## Proje yapısı

```
app.py          # Flask uygulaması ve tüm iş kuralları
db.py           # SQLite şeması ve bağlantı yardımcıları
templates/      # Jinja2 + Bootstrap 5 arayüz şablonları
```

## Notlar

- Bu proje resmi bir muhasebe/e-Fatura yazılımı değildir. e-Fatura, e-Arşiv, e-Defter entegrasyonu ve yasal defter çıktıları içermez.
- Kullanıcı girişi yoktur, yerel ağda / tek kullanıcılı kullanım için tasarlanmıştır. İnternete açmayın.

## Lisans

MIT
