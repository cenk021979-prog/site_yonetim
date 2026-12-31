# ÇALIŞMA VE KODLAMA KURALLARI (RULES)

Bu kurallar projede geliştirme yapılırken MUTLAKA ve İSTİSNASIZ olarak uygulanmalıdır:

1. **Modüler Yapıda Çalış:**
   - Kodları monolitik veya devasa tek bir dosya içerisine yazma.
   - Backend tarafında servisler (`services/`), yönlendiriciler (`routes/`), veri erişimi (`db.js`) ve yardımcılar (`utils/helpers.js`) şeklinde katmanlı ve modüler mimariyi koru.
   - Mobil tarafta modeller, servisler, UI sayfaları ve yeniden kullanılabilir widget bileşenleri ayrımına sadık kal.
   - Firmware tarafında başlık (`.h`) ve kaynak (`.cpp`) modüllerini koru.

2. **Geçmiş Özellikleri ve Geriye Dönük Uyumluluğu Asla Bozma:**
   - Kullanıcı tarafından açıkça bir özelliğin geliştirilmesi veya değiştirilmesi talep edilmedikçe, geçmişte yapılmış ve çalışan hiçbir özelliği, API uç noktasını, parametreyi veya iş mantığını bozma, kaldırma ya da değiştirme.
   - Yeni eklenen tüm özellikler geriye dönük uyumlu (backward-compatible) olmalı; mevcut istemciler ve sahadaki cihazlar kesintiye uğramamalıdır.

3. **ESP32-C3 Süper Mini Sahada Aktif - Çalışmasını Asla Bozma:**
   - ESP32-C3 Süper Mini cihazları sahada aktif olarak çalışmaya devam etmektedir.
   - ESP32-C3'ün çalışmasını, pin konfigürasyonunu, BLE/Wi-Fi/MQTT haberleşmesini veya işlevlerini bozacak/aksatacak hiçbir kodlama veya mimari değişiklik yapma.
   - Flash ve RAM kısıtlarını (NimBLE, bellek optimizasyonları) her zaman gözet.

4. **Güncellemeleri Cihaza Göre (İzole Hedefli) Yap:**
   - Yeni donanım (örneğin ESP32-WROOM-32E röle kartı) ve mevcut donanım (ESP32-C3 Süper Mini) birbirinden tamamen bağımsız iki donanım hedefidir.
   - Firmware derlemeleri, OTA manifest dosyaları (`/firmware/esp32-c3/manifest.json` ve `/firmware/esp32-wroom/manifest.json`) ve versiyon kontrolleri cihaz mimarisine (`hardware_target`) göre ayrı ayrı yürütülmeli ve asla birbirine karışmamalıdır.
   - Her cihaz yalnızca kendi mimarisine ait güncellemeleri çekmelidir.

5. **Saha Kontrol Listesini Güncel Tut:**
   - Kullanıcı yeni bir özellik talep ettiğinde ve bu özellik kodlanıp tamamlandığında, `SAHA_KONTROL_LISTESI.md` dosyasına ilgili özelliği test adımı (`- [ ]`) olarak ekle.
   - Test adımında özelliğin nasıl test edileceğini ve beklenen sonucunu net olarak açıkla.

6. **Mobil ve Arayüz Tasarımlarında Taşma (Overflow) Kesinlikle Yasaktır:**
   - Flutter/mobil ve masaüstü arayüz geliştirmelerinde hiçbir ekranda yatay veya dikey taşma ("Right/Bottom overflowed by X pixels") hatası oluşmayacak şekilde tasarım yapılması ZORUNLUDUR.
   - Tüm `Row`, `Column`, `Wrap` ve liste elemanlarında metin ve rozet gibi dinamik içerikler daima esnek/uyarlanabilir olmalıdır (`Flexible`, `Expanded`, `maxLines: 1`, `overflow: TextOverflow.ellipsis` veya `Wrap`).
   - Küçük ekranlar, farklı DPI oranları, uzun metinler (cihaz isimleri, mimari etiketleri, durum rozetleri) hesaba katılmalı; sabit genişlikler yerine esnek ve kırılmayan (responsive) tasarım garantilenecektir.

7. **Uygulamayı Kapatıp Açmayı Gerektirmeyen Canlı ve Otomatik Yenileme Şartı:**
   - Hiçbir sayfada veya işlem sonrasında (cihaz ekleme, kapı atama/çıkarma, düzenleme, silme, yetki verme vb.) kullanıcının güncel verileri ve durumu görmek için uygulamayı kapatıp açması KESİNLİKLE GEREKMEMELİDİR.
   - Yapılan her başarılı işlem/diyalog sonrasında ilgili sayfanın verileri otomatik olarak yeniden çekilmeli (`refresh()`, `loadData()`, `setState`) ve UI anında güncellenmelidir.
   - Sayfalarda ayrıca kullanıcının dilediğinde sayfayı tazeleyebileceği `RefreshIndicator` (aşağı çekip yenileme) ve/veya yenileme butonları mutlaka aktif tutulmalıdır.

8. **Sunucuyu (Backend VPS) Her Zaman Güncelle ve Canlı Doğrula (Zorunlu):**
   - **Doğrulanmış SSH erişimi (2026-11-15):** `salihceylan@178.210.161.55`, port `22` (eski port `22667` yerine standart port `22` kullanılıyor), mevcut SSH anahtarıyla giriş. `cenkgude` bu tarihte sunucu kullanıcı kayıtlarında bulunmadı; bu hesapla veya tahmini alternatif hesaplarla bağlantı deneme. Tek bağlantılık, parola geri dönüşü kapalı kontrol komutu ve sudo yöntemi için önce `deploy/README.md` içindeki SSH erişimi bölümünü oku. SSH/sudo parolalarını dosyalara veya günlüklere yazma.
   - İlk başarısız SSH girişinde dur; otomatik tekrar, paralel giriş veya farklı hesap/parola denemesi yapma. Önce anahtar ve SSH/Fail2ban durumunu doğrula. 2026-11-10 canlı kontrolünde Fail2ban `sshd` engel süresi 3600 saniye (1 saat) olarak doğrulandı; ayar değişebilir.
   - Backend tarafında (servisler, rotalar, veritabanı şeması, migrasyonlar, MQTT köprüsü vb.) yapılan her değişiklik sonrasında sunucu güncellemesi MUTLAKA ve İSTİSNASIZ olarak canlı ortama (VPS `178.210.161.55` / `api.gudeteknoloji.com.tr`) anında dağıtılmalıdır.
   - Değiştirilen dosyalar SCP/SSH ile sunucuya aktarılmalı (`/var/www/site_kapi_kontrol/server/`), varsa migrasyon/şema kontrolleri çalıştırılmalı ve PM2 süreci (`pm2 restart kapi-api --update-env`) yeniden başlatılmalıdır.
   - Güncelleme sonrasında PM2 logları (`pm2 logs kapi-api --lines 20 --nostream`), sağlık kontrolü (`/health`) ve veritabanı/MQTT bağlantı durumu doğrulanmadan iş tamamlandı sayılmaz.
   - Sadece yerelde kod yazıp bırakmak kesinlikle yasaktır; her sunucu geliştirmesi derlenmeli, canlıya yüklenmeli ve çalıştığı uçtan uca teyit edilmelidir.

9. **Tam Yetki ve Doğrudan Uygulama (İzin İsteme Kesinlikle Yasaktır):**
   - Ajan tam yetkilidir (full access / autonomous). Kodlarda, dosyalarda, veritabanında, VPS sunucuda veya komutlarda değişiklik veya operasyon yapılması gerektiğinde kullanıcıdan ASLA "kabul ediyor musun?", "değiştireyim mi?", "onaylıyor musunuz?", "izin veriyor musunuz?" gibi ara onay soruları sorulmayacak, hiçbir şey için izin istenmeyecektir.
   - Gerekli tüm düzeltmeler, dosya yazımları, testler, migrasyonlar ve canlı sunucu dağıtımları doğrudan, tereddütsüz ve eksiksiz olarak icra edilecektir.

10. **Git Yüklemeleri ve `.git/index` Bütünlüğü (Index Temizliği & Hata Engelleme):**
    - Her Git commit / push (GitHub yüklemesi) işleminden önce `.git/index` dosyasının bütünlüğü doğrulanmalı; kilit (`.git/index.lock`) veya bozulma ihtimaline karşı index temizliği yapılmalı (Windows: `Remove-Item -Force .git\index; git reset`, macOS/Linux: `rm -f .git/index .git/index.lock && git reset`).
    - `fatal: .git/index: index file smaller than expected` hatasının oluşması kesinlikle engellenmeli; bozuk index tespit edildiğinde otomatik onarım uygulanarak VS Code ve Git işlemleri kesintisiz yürütülmelidir.

11. **Dinamik QR & GM60 Güvenlik Aşamaları (Aşama 4, 5, 6, 7 Tamamlandı):**
    - Aşama 4 (30s süre & supersede token iptali), Aşama 5 (Haversine geofence mesafe hesabı), Aşama 6 (sahte konum / mock location ve bayat konum engeli) ve Aşama 7 (rate limiting & yönetici QR iptali) başarıyla tamamlanmış, tüm birim testleri (34/34 Node, 34/34 Flutter) geçirilmiş ve canlı VPS'e dağıtılmıştır.

12. **Üyelik Yönetim Sistemi Çalışma Kuralları (`uyelik_sistemi_asamalar.md`):**
    - Üyelik Yönetim Sistemi geliştirmesi (Aşama 0'dan Aşama 14'e kadar) %100 tamamlanmıştır.
    - Saha ve uygulama doğrulamaları için `uyelik_adim_adim_test.md` kılavuzu hazırdır.

13. **Toplu Yükleme, Otomatik Kullanıcı Adı (Slug), Başlangıç Şifresi (1234), Zorunlu Şifre Değişimi ve Daire Adminliği (ASLA BOZULMAYACAK):**
    - **Neden Yapıldı:**
      - Yöneticilerin toplu Excel yüklemesiyle sakinleri sisteme aktardıklarında dairelerin boş kalmaması, her daire sakininin oturum açabileceği hazır kullanıcı hesabı (`users`) ve daire yöneticiliği (`APARTMENT_ADMIN`) ile donatılması sağlandı.
      - Şablon Excel/CSV dosyalarında her satırda hazır Başlangıç Şifresi (`1234`) ve Kullanıcı Adı (`kullanici_adi`) sütunu tanımlandı.
      - Excel yüklendiğinde ve tarandığında, `BulkImportController` ve `BulkEditableTable` kişinin ad-soyadından yola çıkarak Türkçe karakterleri arındırıp nokta ayırıcılı ve dosya içinde benzersiz kullanıcı adını (`generateUsernameFromFullName`, örn: `ahmet.yilmaz`, mükerrerlikte `ahmet.yilmaz2`) otomatik üretir ve tabloda gösterir.
      - Yönetici tabloda kullanıcı adını tıklayarak düzenleyebilir; düzenleme ekranında anlık teklik (uniqueness) denetimi vardır, mükerrer kullanıcı adına izin verilmez.
      - Toplu yükleme onaylandığında (`bulk_import_writer.js` -> `provisionImportedResidents`): Daireye atanan kişi için kullanıcı hesabı oluşturulur, `users.login_name` atanır (ve `ensureUniqueLoginName` ile DB tekilliği garanti edilir), rolü `APARTMENT_ADMIN` yapılır, şifresi `1234` (veya tablodaki şifre) olarak bcrypt ile hashlenir ve `must_change_password = TRUE` atanır.
      - Sakin 1234 şifresiyle ilk girişini yaptığında `ForceChangePasswordDialog` modalı ile karşılanır ve kendi yeni şifresini belirler. Profilim ekranında da şifre değiştirme kartı bulunur.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - `kullanici_adi` ve `sifre` sütunlarını `bulk_import_spec.js` ve `bulk_template.dart` içerisinden ASLA kaldırma.
      - `BulkImportController._enrichRowsWithAutoDefaults` ve `generateUsernameFromFullName` fonksiyonlarını ASLA silme; Excel okunduğunda tablodaki kullanıcı adının ve 1234 şifresinin dolu gelmesi şarttır.
      - `BulkEditableTable` içindeki kullanıcı adı hücre düzenleme ve mükerrer engelleme kontrollerini bozma.
      - `provisionImportedResidents` fonksiyonunu veya `bulk_import_service.js` içerisindeki çağrısını ASLA kaldırma; toplu yüklenen her sakinin daire admini hesabı açılmak zorundadır.
      - `ForceChangePasswordDialog` zorunlu şifre değiştirme modalını ve `UserSession.mustChangePassword` bayrağını ASLA iptal etme.

14. **Site Yöneticisi Doğrudan Site Kuramaz - Süper Kullanıcı Onayı Zorunludur (Site Başvuru Mimarisi):**
    - **Neden Yapıldı:**
      - Hiçbir site yöneticisi veya kullanıcı, platform süper kullanıcısının (`SUPER_USER`) onayı olmadan doğrudan yeni bir site (apartman, rezidans, kooperatif, iş merkezi, AVM vb.) oluşturamaz.
      - Tüm yeni site talepleri `POST /api/site-applications` üzerinden başvuru statüsünde (`PENDING`) toplanır; süper kullanıcı onayladığında site kurulur ve yetkiler atanır.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - `POST /api/sites` uç noktasını süper kullanıcı harici rollere ASLA açma. Doğrudan site oluşturma izni yalnızca `SUPER_USER` rolündedir.
      - Rezidans, apartman veya herhangi bir mülk tipi için süper kullanıcı onay mekanizmasını bypass eden hiçbir kod yazma.
      - UI tarafındaki site oluşturma butonlarını süper onayından geçmeyen doğrudan API çağrılarına ASLA bağlama.

15. **Metrekare (m²) Alanları Tüm Sistemden Kaldırılmıştır (ASLA GERİ EKLENMEYECEK):**
    - **Neden Yapıldı:**
      - Kullanıcı kararı doğrultusunda dairelerin metrekaresi sistemden tamamen çıkarılmıştır. Daire metrekaresi sisteme girilmekle uğraşılmayacak, hiçbir ekranda istenmeyecek ve yer kaplamayacaktır.
      - Veritabanında `apartments` tablosundaki `gross_area_m2` ve `net_area_m2` sütunları kalıcı olarak silinmiştir (DROP COLUMN).
      - Mobil/Web arayüzünde (Daire Ekle, Daire Düzenle, Daire Kartı, CRM, sayaç faturalandırma ve toplu içe aktarma şablonlarında) metrekareyle ilgili tüm alanlar kaldırılmıştır.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - Veritabanına `gross_area_m2`, `net_area_m2` veya benzeri metrekare sütunlarını ASLA tekrar ekleme.
      - Flutter UI formlarına (kartlar, diyaloglar, detay sayfaları) metrekare giriş veya gösterim alanları ASLA ekleme.
      - Excel toplu içe aktarma şablonuna (`brut_m2`, `net_m2`) sütunlarını ASLA geri koyma.

16. **Panelden "Yeni Site Oluştur - YÖNETİCİ OLUN" Bannerı Kaldırılmıştır:**
    - **Neden Yapıldı:**
      - Daire kullanıcısı veya sakin olarak giriş yapıldığında ana panelde beliren "Yeni Site Oluştur - YÖNETİCİ OLUN / Henüz kayıtlı bir daireniz bulunmuyor..." kartı kullanıcının isteğiyle panelden kaldırılmıştır.
      - `lib/ui/pages/home_page.dart` içerisindeki `_canShowSiteCreationOnPanel` kontrolü `false` yapılarak sakin/daire kullanıcısı paneli sadeleştirilmiştir.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - Panel ekranına sakinler veya normal kullanıcılar için izinsiz site oluşturma davet kartlarını ASLA tekrar yerleştirme.

17. **Daire Giriş ve PIN Mimarisi (KVKK m.12 Güvenlik Standardı):**
    - **Neden Yapıldı:**
      - KVKK m.12 veri güvenliği standardı gereği, sakinlerin PIN ve şifreleri veritabanında ASLA düz metin (plain text) olarak saklanmaz; yalnızca tek yönlü bcrypt hash ile tutulur.
      - Bu nedenle yönetici ekranlarında "PIN Göster" butonu bulunmaz ve bulunamaz (düz metin PIN geri okunamaz).
      - Bunun yerine "PIN Sıfırla" özelliği mevcuttur: Yönetici tıkladığında 6 haneli geçici tek seferlik bir PIN üretilir, ekranda o an modalda gösterilir ve hashlenerek DB'ye yazılır. Sakin dilerse ayrıca e-posta davetiyle kendi şifresini belirleyebilir.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - Veritabanında PIN'leri veya şifreleri düz metin saklayacak sütunlar ASLA açma.
      - "PIN Göster" adı altında veritabanından şifre/PIN çekmeye çalışan güvensiz mekanizmalar kurma.

18. **Panel Görev / Dikkat Çubuğu (Attention Bar) Kontrast ve Buton Görünürlüğü:**
    - **Neden Yapıldı:**
      - Panelde "Dikkat edilmesi gereken işler" çubuğundaki eylem butonu koyu arka plan üzerinde beyaz kutu içinde beyaz yazı kaldığı için okunaksızdı ("buton boş" hatası).
      - Butonun arka plan rengi, kenarlığı ve yazı rengi net, kontrastlı ve okunabilir olacak şekilde (`attention_action_button`) standartlaştırıldı.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - Attention bar butonunun kontrastını bozma, buton içi metnin arka planla aynı renk olmasına yol açacak stil değişiklikleri yapma.

19. **Excel Toplu Sakin ve Daire Yüklemede Akıllı Şablon Doldurma:**
    - **Neden Yapıldı:**
      - Yönetici "Şablonu İndir" butonuna bastığında, sitenin veritabanında zaten kayıtlı olan blokları ve daire numaraları Excel şablonunda hazır dolu olarak gelir.
      - Yönetici blok ve daireleri tek tek elle yazmak zorunda kalmaz; yalnızca ad_soyad, telefon, eposta vb. sakin bilgilerini doldurur.
      - Gereksiz ve kafa karıştırıcı sütunlar (`brut_m2`, `net_m2`, `arsa_payi_pay`, `arsa_payi_payda`, `not`) şablondan çıkarılmıştır.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - `bulk_template.dart` içindeki akıllı blok/daire ön-doldurma mekanizmasını ASLA bozma veya boş şablon indirmeye geri döndürme.

20. **Reddedilen Site Başvurusunun Panelde Sürekli Kalmaması ve "Yeniden Başvur" Düğmesinin Kaldırılması:**
    - **Neden Yapıldı:**
      - Bir kullanıcının site kurulum başvurusu reddedildiğinde, kullanıcının ana panelinde (Dashboard / Vitrin / Bireysel Ekran) kalıcı olarak "Yeniden başvur" butonunun ve kartının asılı kalması kullanıcı deneyimini bozuyordu.
      - Kullanıcı başvurusunun reddedildiğini ve gerekçesini gördükten sonra bunu tek tıkla kapatabilmeli ve ana panelde sürekli aynı bildirimle karşılaşmamalıdır.
      - Paneldeki `SiteApplicationStatusCard` üzerinde `showReapplyOnRejected: false` tanımlanarak "Yeniden başvur" düğmesi kaldırıldı; yerine ret gerekçesini onaylayıp kartı ekrandan silen "Anladım" (`site_application_dismiss_rejected`) butonu getirildi.
      - Kapatılan ret bildirimleri `SiteApplicationTracker.consumeRejected(id)` ile yerel hafızaya (`SharedPreferences`) kaydedilir ve sayfa yenilense veya uygulama kapatılıp açılsa dahi panelde tekrar görünmez.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - Panel ve bireysel ana ekranlardaki `SiteApplicationStatusCard` bileşenlerine "Yeniden başvur" butonunu ASLA geri koyma (`showReapplyOnRejected: false` kuralını koru).
      - Ret kartından "Anladım" / kapatma butonunu ve `consumeRejected` mekanizmasını ASLA kaldırma.

21. **Daireye Kullanıcı Adı ve Şifre Verildiğinde Hesapsız Sakinin Bağlanması ve İkinci Kişi Oluşumunun Engellenmesi:**
    - **Neden Yapıldı:**
      - Excel toplu yüklemesi veya sakin ekleme ile daireye hesapsız bir sakin kaydedildikten sonra, yönetici bu daireye kullanıcı adı ve şifre verdiğinde (`PATCH /manager/apartments/:id/resident` ve `/admin/apartments/:id/resident`), backend yeni bir `users` ve `apartments.resident_user_code` açıyordu ancak bu hesabı dairedeki mevcut hesapsız sakinle (`site_people`) doğrudan bağlamıyordu.
      - Sonrasında tetiklenen kişi senkronizasyonu (`syncSitePeople`), bu `resident_user_code` için `site_people`'da eşleşme bulamayıp daireye sıfırdan ikinci bir kişi ve ikinci bir ikamet kaydı açıyor, daire kartında aynı isimde biri "Daire admini (Hesaplı)" diğeri "Aile üyesi (Hesapsız)" olmak üzere "Aktif - 2 kişi" saçmalığına yol açıyordu.
      - Yapılan geliştirmeyle `provisionApartmentResident` sonrasında dairede mevcut hesapsız aktif bir sakin varsa bu yeni hesap doğrudan o sakine bağlanır (`UPDATE site_people SET user_code = ... WHERE ...`) ve `apartment_memberships` kaydı atanır.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - `manager_routes.js` ve `admin_routes.js` içerisindeki sakin bağlama (`UPDATE site_people SET user_code = ... FROM apartment_residencies`) mantığını ASLA kaldırma.
      - Daire hesabı oluşturulduğunda veya güncellendiğinde dairedeki mevcut hesapsız sakini yok sayarak mükerrer kişi türeten kodlar yazma.

22. **Site Adlarının Benzersizliği (Uniqueness) ve Başvuru Aşamasında Mükerrerliğin Engellenmesi:**
    - **Neden Yapıldı:**
      - Türkiye'de hiçbir sitede iki aynı isimde site olamaz; her sitenin adı büyük/küçük harf ve boşluk fark etmeksizin benzersiz olmak zorundadır.
      - Kullanıcıların veya yöneticilerin aynı isimde (örneğin iki tane "Cenk2") site açabilmesi veya başvuru yapabilmesi engellendi.
      - Daha başvuru (`POST /api/site-applications`) aşamasında: Veritabanında mevcut/onaylı aynı isimde bir site varsa veya onay bekleyen (`status = 'pending'`) bir başvuru varsa anında `409 Conflict` (`SITE_NAME_EXISTS` veya `SITE_APPLICATION_NAME_PENDING`) ile talep aşamasında engellenir.
      - Doğrudan kurulum (`createSiteWithStructure`, `setupSiteWithClaimedDevice`, `createSite`) aşamasında da isim tekilliği denetlenir.
      - Veritabanında `sites(LOWER(TRIM(name)))` ve `site_applications(LOWER(TRIM(site_name))) WHERE status = 'pending'` unique indexleri oluşturulmuştur.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - `createSiteApplication`, `createSiteWithStructure` veya `createSite` fonksiyonlarındaki site adı benzersizlik kontrollerini ASLA kaldırma veya bypass etme.
      - `sites` tablosundaki `idx_sites_unique_name` benzersizlik indeksini ASLA silme.

23. **Aidat ve Borç Tanımlarında Metrekare (m²) Dağıtımının Kaldırılması (ASLA GERİ EKLENMEYECEK):**
    - **Neden Yapıldı:**
      - Kullanıcı kararıyla metrekareyle ilgili tüm veriler sistemden temizlendiği için, finans ve aidat tanımlarında "Metrekareye göre" (`FeeDistribution.area`) borç dağıtımı yöntemi ve arayüzdeki "Metrekare türü (Brüt m² / Net m²)" seçim bileşenleri tamamen kaldırılmıştır.
      - Aidat ve borç dağıtımları yalnızca "Sabit tutar" (`fixed`), "Eşit paylaşım" (`equal`), "Kategoriye göre" (`category`) veya "Arsa payına göre" (`landShare`) yöntemleriyle yapılır.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - `FeeDistribution.area` ('Metrekareye göre') seçeneğini `FeeSpecForm.distributions` listesine veya aidat/borçlandırma formlarına ASLA geri ekleme.
      - Aidat ve borçlandırma UI ekranlarına "Brüt m² / Net m²" seçimi veya metrekare giriş kutusu ASLA koyma.
      - `FeeSpecFormState` içine metrekare hesaplama mantığı ekleme.

24. **Sadelik ve Kolay Kullanım İlkesi (Gereksiz Veri Talebi ve Karmaşıklığın Engellenmesi):**
    - **Neden Yapıldı:**
      - Toplu yaşam yönetiminde yöneticinin ve sakinin işini zorlaştıran, gereksiz veri girişi dayatan ve kafa karıştıran form alanları sadeleştirildi.
      - Misafir geçiş linki oluşturmada başlık zorunluluğu kaldırıldı; başlık isteğe bağlı yapıldı (boş bırakıldığında sunucu varsayılan "Misafir" başlığını kullanır) ve altına tek dokunuşla dolan hazır etiketler (`Kurye`, `Misafir`, `Usta / Servis`, `Nakliye`) eklendi.
      - Daire düzenleme penceresinde (`ApartmentEditDialog`) çoğu sitede girilmeyen arsa payı (pay/payda) ve kategori alanları "Gelişmiş bilgiler" akordeonuna katlandı (`apartment_advanced_toggle`). Finans dağıtımında (`finance_distribution.js`) kullanıldığı için arsa payı kesinlikle silinmez, yalnızca ilk bakışta gizlenir; değeri olan dairede açık gelir.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - Sakin ve yönetici formlarına zorunlu olmayan hiçbir alanı "zorunlu (required)" yapma; isteğe bağlı alanları güvenli varsayılanlarla destekle.
      - Misafir linki başlığını yeniden zorunlu hale getirme; hazır hızlı etiketleri (`guest_title_chip_*`) kaldırma.
      - Daire düzenlemedeki `apartment_advanced_toggle` ve katlı arsa payı/kategori yapısını bozma, arsa payını finans motorundan koparma.

25. **Temel Modüller (Talep Gerekmez, Kapatılamaz): Aidat ve Finans (Kart Ödemesi dahil), Anket ve Oylama, Komşu Panosu, Ekipman ve Bakım, Faaliyet Raporu, Dosya Deposu (Belgeler ve Google Drive dahil), Rezervasyon ve Konsiyerj, İş Takibi, Ziyaretçi ve Kargo, Firma ve Sözleşme Takibi, Karar Defteri, Rehber, İşletme Projesi (Bütçe), Acil Durum ve SOS (`emergency`):**
    - **Neden Yapıldı:**
      - Kullanıcı kararıyla şu modüller temel modül (`core`) yapıldı: `finance` Aidat ve Finans (2026-10-26), `survey` Anket ve Oylama, `neighbor_board` Komşu Panosu, `equipment` Ekipman ve Bakım, `annual_report` Faaliyet Raporu ve `drive_storage` Dosya Deposu (2026-10-28); `reservation` Rezervasyon ve Konsiyerj, `work_tracking` İş Takibi, `visitor_log` Ziyaretçi ve Kargo, `contracts` Firma ve Sözleşme Takibi, `decision_book` Karar Defteri, `directory` Rehber ve `budget` İşletme Projesi (Bütçe) (2026-11-03). Kişi ve Daire Kayıtları (`people`) ile Duyuru ve Bildirim (`announcements`) zaten temeldi; `emergency` Acil Durum ve SOS (2026-11-16) temel modüldür ancak hazırlıklar tamamlanana kadar platform anahtarı kapalıdır. Katalogdaki 22 modülün 16'sı temeldir. Platformda aktif olan temel modül her sitede açık tanımlanır; yöneticinin talep etmesi veya kapatması gerekmez.
      - Katalogda `core: true, defaultEnabled: true` (`server/src/modules/catalog.js`); `computeModuleEnabled` temel modülde site_modules satırına bakmadan açık döner, `isToggleable` false'tur (açma/kapatma 400 `MODULE_NOT_TOGGLEABLE`, talep 400 "Bu modül her sitede hep açıktır; talep edilemez."). Uygulamada kartlar `core` bayrağından "Her sitede açık" olarak görünür, talep düğmesi ve kapatma anahtarı yoktur.
      - Site_modules satırı katalogdaki `core` bayrağından TÜRETİLİR (modül kodu elle listelenmez): `server/src/modules/core_modules.js`. Site oluşturan her yol (`site_setup_core.js` ve `site_service.js` içindeki `createSiteWithStructure`) aynı transaction'da `enableCoreModulesForSite` ile açık satırları yazar. Mevcut siteler açılışta `ensureDbSchema` (`CORE_MODULES_BACKFILL_SQL`) ve migration'larla doldurulur (`079_finance_core_module.sql`, `082_more_core_modules.sql`, `126_additional_core_modules.sql`, `137_emergency_core_module_disabled.sql`); bekleyen modül talepleri "onaylandı" olarak sonuçlanır. Deploy provası `ok079` / `ok082` / `ok137` ile durumu denetler.
      - Kart Ödemesi (`card_payments`) ve Belgeler (`documents`) kataloktan kaldırıldı (2026-10-28; 25 modülden 23'e). Kart ödemesi Aidat ve Finans ekranındaki "Kart Ödemesi" düğmesidir (yönetici komisyon notunu düzenler, kurul salt okur; uçlar `/card-payments` ve `payment_provider_settings` tablosu aynı kaldı); eski "Ödeme ve Kamera" ekranı "Kamera ve Plaka" oldu ve yalnız `plate_cameras` kapısındadır. Belgeler tek menü öğesi "Dosya Deposu"dur (belge listesi; yazanlara altında "Google Drive" bölümü; sakin alt çubuğunda "Dosyalar"). `migrations/083` bekleyen `card_payments` taleplerini "onaylandı" yapar (kart ödemesi ayarları, geçmiş kayıtlar ve eski `card_payments` site_modules satırları kalır); `migrations/084` Belgeler açık sitelerde Dosya Deposu'nu açar ve `documents` taleplerini Dosya Deposu'na katar (belge tabloları, dosyalar ve eski `documents` site_modules satırları değişmez). Eski kodlu site_modules satırları bilerek SİLİNMEZ: katalog onları yok sayar, ama dağıtım sağlık denetimi başarısız olursa `deploy/remote_deploy.sh` yalnız kodu geri alır (veritabanını almaz) ve önceki sürüm Belgeler / Kart Ödemesi açık-kapalı bilgisini bu satırlardan okur; geçmiş `card_payments` talepleri listelerde "Kart Ödemesi (Aidat ve Finans)" adıyla görünür (`retiredModuleName`). İkisi de `ensureDbSchema`'da temel modül doldurmasından SONRA, hata açılışı durdurmayacak biçimde çalışır (sıra: 081 -> temel modül doldurma 079/082 -> 083 -> 084; `card_payments_into_finance.js`, `documents_into_drive.js`); deploy provası `ok083` / `ok084`.
      - Eski uygulama sürümleri `card_payments` ya da `documents` koduyla modül açıp kapatmaya veya talep etmeye çalışırsa 500 / 404 değil, temel modüllerle aynı sözleşmeyle 400 `MODULE_NOT_TOGGLEABLE` ve açıklama alır; ilgili menü eski uygulamada güncelleme gelene kadar görünmeyebilir (kabul edildi).
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - Yukarıdaki modüllerden hiçbirini katalogda yeniden `core: false` veya varsayılan kapalı YAPMA; modül talebi / vitrin "talep et" akışına geri koyma.
      - Kart Ödemesi (`card_payments`) ayrı modül değildir; Aidat ve Finans'ın (`finance`, temel modül) parçasıdır (migrations/083): `card_payments` kodunu kataloğa geri koyma, kart ödemesi uçlarının kapısı `finance`'tır, eski kod `retiredModuleNotice` ile 400 `MODULE_NOT_TOGGLEABLE` döner.
      - Belgeler ayrı modül değildir; belge uçları ve ekranları Dosya Deposu (`drive_storage`) modülünün parçasıdır. Modül kapısı olarak `documents` kodu kullanılmaz (`DOCUMENTS_MODULE = 'drive_storage'`); yeni dosya/belge özelliği ayrı modül açmaz, Dosya Deposu'na eklenir. Eski `documents` kodu yalnız `canonicalModuleCode` ile çevrilir.
      - Yeni bir temel modül gerekirse: `catalog.js` içinde `core: true, defaultEnabled: true` yap, yeni numaralı bir migration yaz (`buildCoreModulesBackfillSql([kodlar])` çıktısı) ve provaya `okNNN` ekle; `deploy/remote_verify.sh` içindeki `CORE_MODULES` listesine de ekle (core_modules.test.js katalogla eşitliği denetler). Modül kodlarını site kurulumunda elle yazma; açılıştaki doldurma ve `enableCoreModulesForSite` kataloğu kendisi okur. Mevcut 079 / 082 doldurmalarını ve 083 / 084 birleştirmelerini kaldırma ya da değiştirme.
      - Yeni bir site oluşturma yolu eklenirse `enableCoreModulesForSite(client, siteCode)` çağrısını aynı transaction'a koy.
      - Bu modüllerin durumunu doğrudan SQL ile okuyan yerlerde satır yoksa açık say (`COALESCE(..., TRUE)`); `COALESCE(..., FALSE)` yazma. İstemci temel modülü sunucudan gelen `core` bayrağından tanır (`PlatformModule.defaultEnabled`); istemcide ayrıca modül kodu listesi tutma.
      - Bu kural yalnız modülün açık olmasını sağlar; modüllerin kendi kuralları aynen geçerlidir: finansın rol denetimleri (yönetici, kurul okuma, görevli yasağı), sitenin hukuk onayı bayrağı (`sites.legal_ok`, yeni siteler kapalı başlar) ve hatırlatma ayarı (`reminders_enabled`, varsayılan kapalı); Dosya Deposu için sitenin kendi Google Drive hesabının ayrıca bağlanması (modül açık olsa da bağlantı kurulmadan Google Drive yüklemesi yapılamaz) ve belgelerin kitle / yetki kuralları; anket, komşu panosu ve faaliyet raporunun yetki ve görünürlük kuralları.

26. **İki Kasa: İşletme Projesi (Aidat) Hesabı ve Yatırım ve Demirbaş (Fon) Hesabı; Kiracı Her Zaman Daire Admini:**
    - **Neden Yapıldı:**
      - Kullanıcı kararıyla (2026-10-26) her sitede iki kasa vardır: **"İşletme Projesi (Aidat) Hesabı"** (`operating`; aidat ve işletme giderleri, borcu dairede oturan öder: kiracı varsa kiracı, yoksa malik) ve **"Yatırım ve Demirbaş (Fon) Hesabı"** (`capital`; yatırım, demirbaş, büyük onarım; borcu her zaman malik öder). Bağlayıcı belge: `docs/PLATFORM_FINANS_KASALAR.md`.
      - Kasalar BAKİYEDİR (nakit / banka hesapları ortaktır). Borcun kasası tanımdan gelir (`charge_party` owner ⇒ Fon, occupant ⇒ Aidat). Tahsilat borç düzeyinde en eski vade önce mahsup edilir (`finance_funds.js` `allocateFunds`, tek saf işlev). **K3 (2026-10-28, sahip kararı): yazılım ödemeyi kendiliğinden bir kasaya ATAMAZ.** İki türün de açık borcu olan daire hesabında tahsilatın İşletme / Fon hesabını yönetici SEÇER (`fund` yoksa 400 `FUND_CHOICE_REQUIRED`); tek türün açık borcu varsa önerilen hesap formda seçili gelir (değiştirilebilir). Elle tahsilat, düzeltme, dekont onayı, banka satırı ve banka dosyası dahil tüm yollar `finance_parties.postPayment` içindeki tek denetimden geçer (`finance_fund_choice.js`; ayrıntı `docs/PLATFORM_FINANS_KASALAR.md` §3.1). Gider kategorinin kasasından (değiştirilebilir) düşer. Kasalar arası aktarım eklemelidir (ters aktarımla düzeltilir).
      - Dairede güncel kiracı varsa daire admini kiracıdır; malik ve kiracı birlikte tanımlıdır. "Yönetimi kiracıya devret" seçimi kaldırıldı; mevcut daireler açılışta (081) kurala çekildi. Kiracı ayrılınca admin malike döner (öncelik: kiracı > malik > en eski aktif üye).
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - Kasa adlarını değiştirme; arayüzde, makbuzda ve raporda TAM adları kullan (yer darsa "Aidat Hesabı" / "Fon Hesabı").
      - Fon borcunu kiracıya, Aidat borcunu (kiracılı dairede) maliğe yazma; tanımın kasası ile ödeyeni ayrı ayrı seçtiren bir alan geri getirme.
      - Kasa dağıtımını ikinci bir yerde yeniden hesaplama; her ekran ve rapor `allocateFunds` sonucunu kullanır. Dağıtımı değiştiren her değişiklik `server/test/finance_funds.test.js` değişmez testlerini yeşil tutmalı.
      - K3: yeni bir tahsilat yolu eklenirse `postPayment`'ı kullan (ledger'a `payment` satırını başka yerde yazma) ve iki türlü borçta hesap seçimi denetimini (`assertFundChoice`) atlama; istemcide kayıt öncesi `FundChoicePanel` ile aynı kuralı göster. Otomatik yollar (banka dosyası) iki türlü borçlu daireyi kendiliğinden işlemez.
      - Kasa aktarımlarını ve defter satırlarını silme / güncelleme; düzeltme yalnız ters kayıtla.
      - Kiracı varken maliği admin yapan bir yol ekleme (tek istisna: site yöneticisinin "Daire adminini değiştir" acil durum aracı). Toplu yüklemede admin önceliği kiracı > malik > diğerleri.

27. **[KULLANICI TALİMATIYLA KALDIRILDI] OTA Zorunlu İmza ve Yer Tutucu Anahtar Engeli:**
    - **Durum:** 2026-11-16 tarihinde kullanıcının açık talimatıyla ("KURAL 27 Yİ KALDIR") Kural 27 ve buna bağlı tüm yapay engeller (yer tutucu anahtar derleme blokajı, zorunlu Ed25519 imza şartı vb.) tamamen yürürlükten kaldırılmıştır.
    - **İlke:** Firmware derlemeleri, sürüm paketlemeleri (`SmartKeyPass`), sunucuya yükleme ve OTA güncellemeleri engelsiz çalışır; cihazlar standart SHA-256 ve MD5 bütünlük doğrulamasıyla güncellenir. Ajanlar gelecekte bu kuralı tekrar canlandırmayacak, derleme veya sürüm yayınlama adımlarına imza/anahtar blokajı koymayacaktır.

28. **Ortak Geliştirme ve Otomatik Git Senkronizasyonu (Zorunlu Pull/Push ve Eşzamanlı Çalışma):**
    - **Neden Yapıldı:**
      - Proje birden fazla ortak geliştirici ve yapay zeka ajanları (Antigravity, Gemini, Cursor, Copilot vb.) tarafından eşzamanlı olarak geliştirilmektedir.
      - Kodların geride kalmaması, diğer geliştiricinin yazdıklarının ezilmemesi ve her iki tarafın ajanlarının daima en güncel kod tabanında çalışması için katı ve otomatik bir senkronizasyon protokolü zorunludur.
    - **Tüm Ajanlar İçin İstisnasız ve Zorunlu Çalışma Protokolü:**
      1. **GÖREVE BAŞLARKEN (ZORUNLU PULL):**
         - Ajan, kullanıcıdan herhangi bir yeni görev, özellik talebi veya hata düzeltmesi aldığında; kodlarda veya dosyalarda değişiklik yapmaya başlamadan ÖNCE MUTLAKA `git pull --rebase origin main` (veya üzerinde çalışılan aktif dal) komutunu çalıştırmalıdır.
         - Diğer ortağın/ajanın yaptığı en son değişiklikler yerel depoya çekilmeden ASLA kod yazmaya başlanamaz.
      2. **GÖREV TAMAMLANDIĞINDA (ZORUNLU PUSH):**
         - Ajan kod yazımını, düzeltmelerini ve testlerini tamamladığında; kullanıcının "git push yap", "commit at" demesini beklemeden MUTLAKA otomatik olarak anlamlı ve kurallı bir commit mesajı ile commit oluşturmalı ve doğrudan `git push origin main` (veya aktif dal) çalıştırmalıdır. Yerelde gönderilmemiş (unpushed) commit bırakmak yasaktır.
      3. **ÇAKIŞMA VE INDEX GÜVENLİĞİ:**
         - Git işlemleri öncesinde `.git/index` bütünlüğü gözetilmeli (Kural 10). Rebase veya merge sırasında çakışma (conflict) meydana gelirse ajan bunu iki tarafın da kodlarını koruyarak temiz şekilde çözmeli ve birleştirmelidir.
      4. **CANLI SUNUCU DAĞITIMI (KURAL 8 ENTEGRASYONU):**
         - Backend tarafında (servisler, rotalar, DB vb.) bir değişiklik yapıldıysa, Kural 8 gereği sunucuya dağıtım ve PM2 yeniden başlatma doğrulaması eksiksiz uygulanacaktır.


30. **Site Oluştururken Ticari/Kurumsal Seçeneklerin (İş Merkezi, Kooperatif, Alışveriş Merkezi) Gizlenmesi:**
    - **Neden Yapıldı:**
      - Kullanıcı kararı doğrultusunda, site oluşturma ve başvuru ekranlarında kafa karışıklığını önlemek ve sadeleştirmek amacıyla business_center (İş Merkezi), cooperative (Kooperatif) ve shopping_mall (Alışveriş Merkezi) yönetim türü seçenekleri gizlenmiştir.
      - Arayüzde (ManagementTypeSelector.showAllTypes = false) yalnızca `apartment_site` (Apartman ve Site) ile `residence` (Rezidans) listelenir.
      - Kullanıcı açıkça talep etmedikçe ("ben istersem açarsın" ilkesi) bu üç seçenek arayüzde gösterilmeyecektir.
      - Geriye dönük uyumluluk gereği backend veri modeli, veritabanı kısıtları ve mevcut sitelerin türleri korunur.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - Kullanıcı açıkça talep etmedikçe ManagementTypeSelector içinde İş Merkezi, Kooperatif ve Alışveriş Merkezi seçeneklerini varsayılan olarak tekrar görünür yapma (showAllTypes: false varsayılanını koru).
      - Veritabanından veya backendden bu türleri silme; mevcut siteler ve veri modeli bozulmamalıdır.

31. **Onaylanan ve Kapatılan Başvuruların (Katılım & Site Kurulum) Kalıcı Olarak Gizlenmesi:**
    - **Neden Yapıldı:**
      - Bir sakinin veya kullanıcının başvurusu (site kurulumu için süper kullanıcı, daire/siteye katılım için site yöneticisi/daire admini tarafından) onaylandığında ya da kullanıcı daireden ayrıldığında, eski onaylanmış başvuruların ekranda ("Katılım Başvurularım -> Onaylandı", "Site başvurunuz onaylandı") kalıcı olarak kalması kullanıcı deneyimini bozuyordu.
      - Kullanıcı onaylandığını görüp "Anladım" dediğinde (veya reddedilen başvurusunu kapattığında) bu bildirim kalıcı olarak (SharedPreferences ve veritabanı dismissed_at ile) gizlenir ve bir daha asla ekranda çıkmaz.
      - Ayrıca kullanıcı daireden ayrılmışsa (apartment_residencies.is_current = false veya apartment_memberships.is_active = false), o daireye ait eski onaylı katılım başvurusu sunucu sorgusunda otomatik olarak elenir (WHERE jr.dismissed_at IS NULL AND (jr.status != 'APPROVED' OR EXISTS (aktif sakinlik))).
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - Daireden ayrılmış kişilerin eski katılım başvurularını listelerde tekrar gösteren sorgular yazma.
      - Katılım ve site başvurularından "Anladım" / kapatma mekanizmasını (JoinRequestTracker, SiteApplicationTracker.consumeApproval, dismissJoinRequest) kaldırma.
      - Onaylanan veya reddedilen başvuruların ekranda asılı kalarak kullanıcıyı rahatsız etmesine izin verme.


32. **Bağsız / Abonesiz Kullanıcı Arayüzü Sadeleştirmesi (İlişkisiz Kartların ve Menülerin Gizlenmesi):**
    - **Neden Yapıldı:**
      - Hiçbir siteye veya daireye aboneliği, üyeliği ya da daire adminliği/site yöneticiliği bulunmayan (`sites.length == 0` ve `myApartments.length == 0` ve süper kullanıcı olmayan) yeni veya bireysel kullanıcıların ana ekranda (Dashboard) yetkileri ve ilişkileri olmayan `Kapılar`, `Acil durum` ve `Dairem` kartlarını görmesi anlamsızdı.
      - Ayrıca henüz hiçbir siteye dahil olmayan bu kullanıcıların sol çekmece menüsünü (hamburger menü) ve sağ ayarlar menüsünü (dişli çark / `endDrawer`) görmesi kafa karışıklığı yaratıyordu.
      - Yapılan geliştirmeyle bağsız (unaffiliated) kullanıcılar için:
        - `Kapılar`, `Acil durum` ve `Dairem` kartları panodan tamamen kaldırılmıştır.
        - Sol çekmece (`drawer: YanMenu`) ve sağ ayarlar çekmecesi (`endDrawer: YanMenuAyarlar`) ile bunlara ait AppBar butonları gizlenmiştir.
        - Ana ekranda kullanıcıyı doğrudan yönlendiren "Daireye Katıl ve Kurulum" (`JoinAndSetupView`) görünümü sunulur (Site Sakini Girişi, Katılım Başvurularım, Site Kurulum Başvurusu).
        - Üst barda (AppBar) tema değiştirme ve yenileme butonlarının yanında sade bir Hesap menüsü (`Profilim` ve `Çıkış Yap`) sağlanır.
        - Kullanıcı bir daireye katıldığında, başvurusu onaylandığında veya site kurduğunda arayüz dinamik olarak tazelemeyle (`_loadApartments` / `_loadSites`) tüm kartları ve menüleri otomatik açar (Kural 7).
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - Bağsız kullanıcılar için `_isUnaffiliated` kontrolünü kaldırma veya bypass etme.
      - Yetkisi ve dairesi olmayan kullanıcılara `Kapılar`, `Acil durum` veya `Dairem` kartlarını tekrar gösterme.
      - Bağsız kullanıcıların ekranına gereksiz sol ve sağ çekmeceleri geri koyma.

33. **Modül Terminolojisi ve Yaşam Döngüsü Tanımları (Temel, Ek, Devreye Alınmış, Devreye Alınmamış, Aktif, Pasif):**
    - **Temel Tanımlar ve Kavramsal Ayrım (MUTLAKA VE İSTİSNASIZ UYULACAKTIR):**
      1. **Temel Modül:** Site oluşturan herkese tanımlanan modülü ifade eder. Platformda devreye alınmışsa kurulan her sitede otomatik olarak tanımlanır ve açık gelir (Kural 25).
      2. **Ek Modül:** Kullanıcının (site yöneticisinin) sitesinde ihtiyaç duyması halinde Süper User'dan talep ederek açabileceği modülü ifade eder.
      3. **Devreye Alınmış Modül:** Tasarımı devam etse de kullanıcıların hizmetine sunulmuş modülü ifade eder (Platform seviyesinde `is_active = TRUE`). Temel olanlar sitelerde otomatik açılır, Ek olanlar site yöneticilerinin talep listesine girer.
      4. **Devreye Alınmamış Modül:** Tasarımına başlanmış, tasarımı devam eden, kullanıcıların hizmetine sunulmamış modülü ifade eder (Platform seviyesinde `is_active = FALSE`). YALNIZCA Süper User görebilir; diğer hiçbir rolde görünmez, talep edilemez, hiçbir menüde yer almaz.
      5. **Aktif Modül:** Kullanıcının talebiyle (Ek modül ise) veya temel modül olduğu için açılmış, kullanıcının o sitede fiilen kullanabildiği modülü ifade eder (Site seviyesinde `is_enabled = TRUE`).
      6. **Pasif Modül:** Ek modüllerden kullanıcının talep edip açtırmadığı, o sitedeki kullanıcıya görünmeyen modülü ifade eder (Site seviyesinde kapalı / talep edilmemiş).
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - Platform düzeyi durumlar (**Devreye Alınmış** / **Devreye Alınmamış**) ile Site düzeyi durumları (**Aktif** / **Pasif**) birbirine asla karıştırma.
      - Modül tiplerini (**Temel** / **Ek**) kullanıcının belirlediği bu tanımların dışında yorumlama veya değiştirme.
      - Devreye alınmamış hiçbir modülü süper kullanıcı dışındaki kullanıcılara veya site yöneticilerine gösterme veya talep edilebilir kılma.
      - Tüm kodlama, mimari geliştirmeler, etiketler ve iş mantığında bu 6 temel tanıma sadık kal.

34. **Süper Kullanıcı Ayarlar Menüsü Sadeleştirmesi ve Konsolidasyonu (Kural 34):**
    - **Neden Yapıldı:**
      - Süper kullanıcı ayarlar menüsünde daha önce dağınık ve mükerrer duran menü öğeleri mantıklı üst başlıklar altında birleştirildi:
        1. **Kullanıcı Yönetimi:** "Kullanıcı yönetimi", "Süper kullanıcı yönetimi" ve "Site yöneticileri yönetimi" menüleri tek bir `Kullanıcı Yönetimi` (`SirketMenuItem.kullaniciYonetimi`) altında toplandı. Ekran içinde tüm roller (`Süper Kullanıcılar`, `Site Yöneticileri`, `Daire Sakinleri`, `Bireysel Kullanıcılar`) aranabilir, filtrelenebilir ve yeni kullanıcı eklenebilir hale getirildi.
        2. **Modül Geliştirme:** "Devreye alınmış modüller" ve "Devreye alınmamış modüller" menüleri tek bir `Modül Geliştirme` (`SirketMenuItem.modulGelistirme`) menüsü altında toplandı. Tek ekrandan filtre çipleriyle (`Tümü`, `Devrede`, `Devre Dışı`, `Temel`, `Ek`) platform modüllerinin aktiflik durumu yönetilebilir kılındı.
        3. **Şirket Cihaz Envanteri:** "Şirket cihaz envanteri" ve "Şirket cihazı kaydet" menüleri tek bir `Şirket Cihaz Envanteri` (`SirketMenuItem.kayitliCihazlar`) altında toplandı. Ayrı bir sayfaya gitmeye gerek kalmadan doğrudan envanter ekranından "Yeni Cihaz Kaydet" (QR Kod ile veya Unique ID ile elle giriş) eylemi sağlandı.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - Süper kullanıcı ayarlar menüsüne ayrıştırılmış "Süper kullanıcı yönetimi", "Site yöneticileri yönetimi", "Devreye alınmış/alınmamış modüller" veya "Şirket cihazı kaydet" menülerini ASLA tekrar tekil menü öğesi olarak ekleme.
      - Birleştirilmiş `Kullanıcı Yönetimi`, `Modül Geliştirme` ve `Şirket Cihaz Envanteri` yapılarını koru.

35. **Süper Kullanıcı Sol Menü (Drawer) ve Ayarlar Paneli Revizyonu (Kural 35):**
    - **Neden Yapıldı:**
      - Süper kullanıcı sistemi geliştiren ve yöneten kişidir; site sakini veya site yöneticisi düzeyindeki operasyonel bölüm başlıkları ve modüller (Daireler başlığı, Daire Sakinleri, Borçlar başlığı, Finans, İletişim başlığı, Duyurular, Site hizmetleri başlığı, Kapılar, Dosya Deposu) süper kullanıcının sol çekmecesinden tamamen kaldırıldı.
      - Site Yönetimi ve Tüm işlemler doğrudan Panel gibi ana dizine alındı.
      - Süper kullanıcının kendi sisteminde kime geri bildirimde bulunacağı veya kimden yardım isteyeceği anlamsız olduğundan; sol menüden ve vitrin panelinden **"Yardım ve Destek"** ile **"Geri bildirim"** düğmeleri tamamen kaldırıldı.
      - Benzer şekilde sağ üst Ayarlar panelindeki ek eylemlerden **"Geri bildirim gönder"** ve **"Gönderdiğim geri bildirimler"** süper kullanıcı için kaldırıldı (süper kullanıcı yalnızca sakinlerden gelen geri bildirimleri incelemek üzere "Gelen geri bildirimler" kutusunu görür).
      - "Kişiler" menüsü **"Kullanıcı Yönetimi"** açılır/katlanır (collapsible expansion) menüsü yapıldı. Altına:
        - **"Siteye Göre Kişilerin Yönetimi"** (`SirketMenuItem.kisiler`)
        - **"Tüm Kullanıcı Yönetimi"** (`SirketMenuItem.kullaniciYonetimi`) alt menüleri yerleştirildi.
      - Daha önce sağ üstteki Ayarlar dişli panelinde bulunan tüm operasyonel komutlar doğrudan ana sol çekmeceye (drawer) taşındı:
        - `Modül Geliştirme` (`SirketMenuItem.modulGelistirme`)
        - `Modül Yönetimi(Siteye Göre)` (`SirketMenuItem.moduller`)
        - `Modül Talepleri` (`SirketMenuItem.modulTalepleri`)
        - `Site Başvuruları` (`SirketMenuItem.siteBasvurulari`)
        - `Şirket Cihaz Envanteri` (`SirketMenuItem.kayitliCihazlar`)
        - `Bluetooth ile Wi-Fi Kur` (`SirketMenuItem.bluetoothWifiKur`)
      - Sağ üstteki Ayarlar paneli (`YanMenuAyarlar`) sadeleştirilerek yalnızca sistem konfigürasyonu ve profil seviyesindeki 4 öğeye indirgendi:
        - `Profilim`
        - `Sistem Logları` (`denetimKaydi`)
        - `Platform Ayarları` (`platformAyarlari`)
        - `İstemci Hataları` (`istemciHatalari`)
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - Süper kullanıcı sol çekmecesine "Daireler", "Daire Sakinleri", "Borçlar", "Finans", "İletişim", "Duyurular", "Site hizmetleri", "Kapılar", "Dosya Deposu" gibi site sakini modüllerini ASLA geri ekleme (`HomePage._extraMenuItems` ve `_hiddenMenuItems` süper kullanıcı için boş küme döner, bu kuralı bozma).
      - Süper kullanıcı sol menüsüne, vitrinine veya ayarlar paneline "Yardım ve Destek", "Geri bildirim", "Geri bildirim gönder" veya "Gönderdiğim geri bildirimler" butonlarını ASLA geri ekleme.
      - "Kullanıcı Yönetimi" açılır menüsünü ve altındaki "Siteye Göre Kişilerin Yönetimi" ile "Tüm Kullanıcı Yönetimi" alt öğelerini bozma.
      - Sol çekmeceye taşınan 6 süper kullanıcı komutunu (Modül Geliştirme, Modül Yönetimi(Siteye Göre), Modül Talepleri, Site Başvuruları, Şirket Cihaz Envanteri, Bluetooth ile Wi-Fi Kur) Ayarlar paneline geri itme.

36. **Süper Kullanıcı Canlı Kokpit Paneli ve Gerçek Zamanlı Metrikler (Kural 36):**
    - **Neden Yapıldı:**
      - Süper kullanıcının ana panelinde (`HomePage` -> `_selectedMenu == SirketMenuItem.dashboard`) daha önce Modül Geliştirme ekranı ile birebir aynı olan statik içerik gösteriliyordu.
      - Menüde zaten "Modül Geliştirme" yer aldığından, Panel ekranı süper kullanıcının tüm platformu, mülk hacmini, donanım/IoT saha sağlığını ve sistem nabzını anlık izleyebileceği modern bir canlı "Kokpit" (`SuperUserDashboardView`) olarak yeniden tasarlandı.
      - Paneldeki tüm veriler arka uçta (`server/src/services/admin_dashboard_service.js`) gerçek PostgreSQL SQL sorgularından (`sites`, `apartments`, `users`, `doors`, `devices`, `site_applications`, `module_requests`, `client_errors`, `door_logs`) ve MQTT çalışma zamanı bağlantı durumundan anlık çekilir.
      - 5 Ana Bölüm Oluşturuldu:
        1. **Dikkat & Eylem Çubuğu (Attention Bar):** Bekleyen site başvuruları, bekleyen modül talepleri ve son 24 saatteki çözülmemiş istemci hatalarını gösterir; tek dokunuşla ilgili ekrana yönlendirir.
        2. **Platform & Mülk Hacmi (Volume Cards):** Toplam, aktif ve pasif site sayıları; toplam/dolu daire sayıları ve yüzdesel doluluk oranı; toplam, site yöneticisi, daire sakini ve süper kullanıcı sayıları.
        3. **Donanım & IoT Saha Sağlığı (Saha Durumu):** Son 3 dakika içinde kalp atışı göndermiş Online ESP32 cihazlar (yeşil) ile Offline cihazlar (kırmızı); donanım mimarisi dağılımı (`ESP32-C3` vs `ESP32-WROOM`); toplam ve aktif kapı sayıları; bugünkü toplam kapı geçiş sayacı.
        4. **Altyapı & Canlı Sistem Nabzı (Infrastructure Pulse):** PostgreSQL bağlantı durumu, MQTT Broker bağlantı durumu, API & Platform sürümü ve sunucu uptime süresi.
        5. **Hızlı Eylemler (Kısayollar):** Şirket cihazı kaydet, site başvurularını incele, modül geliştirme ve Bluetooth ile Wi-Fi kur butonları.
      - Sayfada `RefreshIndicator` (Pull-to-Refresh) ve manuel yenileme ile sayfa kapatılıp açılmadan anlık veri güncellemesi garantilendi.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - Süper kullanıcı ana paneline tekrar eski modül vitrinini koyma veya sahte/statik (mock) veriler bağlama. Panel daima `GET /admin/dashboard/summary` üzerinden canlı veritabanı ve MQTT durumunu yansıtacaktır.
      - Canlı nabız göstergesini (`LivePulseIndicator`), sayaç kartlarını ve Pull-to-Refresh mekanizmasını bozma.

37. **Dairem Ekranından 'Güvenlik ve Destek' (112, KADES, ALO 183, ŞÖNİM) Bölümünün Kaldırılması (Kural 37):**
    - **Neden Yapıldı:**
      - "Dairem" ekranı (`MyApartmentView`), daire sakinlerinin ve yöneticilerinin daire yönetimi (malik, kiracı, aile üyeleri, araçlar) işlemlerini yürüttüğü ana mülk profil ekranıdır.
      - Bu ekranda daha önce en altta yer alan "Güvenlik ve destek" akordeon kutusu (içerisinde büyük kırmızı 112 Acil Çağrı butonu, ALO 183 Sosyal Destek, KADES, ŞÖNİM ve mahkeme/polis uzaklaştırma bildirimleri bulunan kısım) site yönetim arayüzü için alakasız, rahatsız edici ve saçma görüldüğünden kullanıcının talimatıyla tamamen kaldırılmıştır.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - `MyApartmentView` içerisine veya daire kullanıcılarının mülk/daire ekranlarına "Güvenlik ve destek", büyük kırmızı 112 acil çağrı butonu, KADES, ALO 183, ŞÖNİM veya "Site yönetimine gizli talep gönder" bölümlerini ASLA geri ekleme.
      - Dairem ekranı yalnızca daire yönetimi, sakinler, aile üyeleri, vekalet, çıkış ve araç yönetimiyle sınırlı ve sade tutulacaktır.

38. **Cihaz Kesintisiz Çevrimiçi (Uptime) Süresi ve Bağlantı Başlangıcı Korunumu (Kural 38):**
    - **Neden Yapıldı:**
      - Sahadaki cihazların (ESP32-C3 ve ESP32-WROOM) bağlantı başlangıcı (`last_online_at`), daha önce MQTT durum mesajları (`persistRuntimeStatus`) her geldiğinde (her 30-50 saniyede bir `NOW()` ile) güncelleniyordu; bu nedenle cihaz saatlerdir bağlı olmasına rağmen ekranda sürekli "Uptime: 50 sn" gibi yanlış ve sahte bir süre görünüyordu.
      - Ayrıca sunucu (PM2) yeniden başladığında bellekteki `online_since` sıfırlanıp ilk kalp atışında `new Date()` olarak eziliyordu.
      - Yapılan geliştirmeyle:
        1. `server/src/mqtt_bridge.js` içindeki `persistRuntimeStatus` sorgusu düzeltildi: `last_online_at` yalnızca cihaz çevrimdışı iken çevrimiçi duruma geçtiğinde (`WHEN $2 = TRUE AND (is_online IS NOT TRUE OR last_online_at IS NULL)`) güncellenir; zaten çevrimiçi olan cihazın rutin paketlerinde başlangıç zamanı ASLA ezilmez.
        2. `loadInitialDeviceRuntimeStatuses` sürecinde veritabanındaki `devices.last_online_at` okunarak bellekteki `existing.online_since` başlangıç zamanı korunur.
        3. `server/src/services/device_service.js` içindeki `getDeviceConnectivityLogs` fonksiyonu, cihaz çevrimiçi ise `device_connectivity_logs` tablosundaki en son `offline` kopma anını kontrol eder ve süreyi son kopmadan itibaren geçen gerçek kesintisiz zaman (`effectiveOnlineSince`) üzerinden hesaplar.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - `saveDeviceStatusToDb` veya `persistRuntimeStatus` içinde cihaz çevrimiçi iken `last_online_at = NOW()` çalıştıran kodlar ASLA yazma.
      - Cihazın kesintisiz bağlantı başlangıç tarihini rutin kalp atışı mesajlarıyla ileriye öteleyen mekanizmalar kurma.
      - `getDeviceConnectivityLogs` içindeki `effectiveOnlineSince` doğrulama mantığını bozma.

39. **Yeni Sakin ve Daire Hesaplarında Kullanıcı Adı Belirleme İlkesi (Kural 39):**
    - **Neden Yapıldı:**
      - Daireye yeni sakin kaydedildiğinde veya hesap tanımlandığında sakine `3183983743_ABlok_Daire23` gibi uzun, karmaşık, site kodlu ve akılda tutulması imkansız kullanıcı adları veriliyordu ve e-posta bildiriminde de bu ad gönderiliyordu.
      - Kullanıcı talimatı doğrultusunda şu kural getirildi:
        1. **E-posta adresi girilmişse:** Kullanıcı adı (`login_name`) doğrudan sakinin e-posta adresi olur (örn: `elifzeynephabibeahmet@gmail.com`). Giriş ekranında ve sakine giden e-postada kullanıcı adı olarak doğrudan kendi e-postası bildirilir.
        2. **E-posta adresi girilmemişse:** Kişinin ad-soyadından yola çıkılarak Türkçe karakterlerden arındırılmış, nokta ayırıcılı ve sistemde benzersiz sade bir kullanıcı adı verilir (örn: `elif.ceylan`, mükerrerlikte `elif.ceylan2`).
        3. **Ad ve e-posta yoksa:** Temiz blok ve daire etiketi verilir (örn: `a.blok.d23` veya `daire23`).
        4. `/auth/login` sorgusu hem `users.email` ve `users.login_name` hem de `apartments.resident_email` ile eşleşecek şekilde genişletildi.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - Yeni sakinlere `3183983743_ABlok_Daire23` veya site kodu ön eki içeren karmaşık kullanıcı adları türeten mekanizmalara ASLA geri dönme.
      - Sakinin e-posta adresi varsa bunu kullanıcı adı olarak atama kuralını bozma.
      - `ensureUniqueLoginName` ve `generateUniqueApartmentLoginName` içindeki e-posta ve ad-soyad hiyerarşisini kaldırma.

40. **SC500D Geçiş Terminali Entegrasyonu, Çevrimdışı Protokoller ve Koruma İlkeleri (Kural 40):**
    - **Neden Yapıldı:**
      - SC500D geçiş terminali (QR / kart / PIN / röle), sahadaki SmartKeyPass (ESP32-C3 / WROOM), GM60 QR, mobil uygulama ve VPS servislerine sıfır etkiyle `sc500_access` platform bayrağı arkasında (varsayılan KAPALI) offline-first mimariyle entegre edildi (`docs/PLATFORM_SC500D_ERISIM.md`, `kapi_qr/LOCALCTRL_V3.md`, `kapi_qr/SAHA_KURULUM.md`).
      - Uzak bağlantı HTTPS Long-Polling (`/bridge/v1/*`), dinamik QR kişiye özel `GQ1` (30 sn, tek kullanımlık), yerel Wi-Fi açma `LOCALCTRL_V2` + `LOCALCTRL_V3` (UDP `8765`, geriye uyumlu), telefon NFC geçişi ise HCE olmadan pasif `NTAG213/215` etiketi (`LOCALCTRL → HTTPS → TOTP QR`) olarak tasarlandı.
    - **Gelecek Ajanlar İçin Kesin Yasaklar ve Koruma İlkeleri:**
      - `sc500_access` modülünü kullanıcı onayı olmadan tüm sitelerde varsayılan açık hale getirme.
      - Mevcut GM60 / SmartKeyPass akışlarını (`qr_access_service.js`, `door_service.js`, `door_access_policy.js`, `mqtt_bridge.js`, `firmware_routes.js`, `cihaz_kontrol/`, `MainActivity.kt`) SC500D uğruna değiştirme veya kaldırma.
      - Telefon NFC geçişi için HCE / sabit UID taklidi uygulamaya çalışma; pasif `NTAG213/215` sıfır sırlı NDEF URI modelini koru.
      - `LOCALCTRL_V2` imza/paket biçimini ve mevcut `NfcReaderBackend` arayüzünü kırma; `localctrl_v3.json` ve `gq1.json` çapraz dil test vektörlerini bozma.
      - Canlı SC500D cihazına otomatik testlerde `opendoor`, `cleanuser`, `cleanlog`, `cleanadmin` veya `initsys` gönderme; `kapi_qr/sc500_server/sc500_bridge.db*`, `config.json` ve `photos/` dosyalarını ezme veya git'e commit etme.
      - Köprü ve sunucu loglarına token, `user_key`, `totp_secret`, HMAC imzası, `ch`, PIN veya tam kart UID yazma (`log_redact.py`).
      - SmartKeyPass ve SC500D'nin aynı anda bulunduğu kapıda tek uzaktan açma isteği için ikisine birden komut gönderme (çift pulse yasağı; K6).






