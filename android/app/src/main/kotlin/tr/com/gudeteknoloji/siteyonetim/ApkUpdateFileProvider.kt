package tr.com.gudeteknoloji.siteyonetim

import androidx.core.content.FileProvider

/**
 * Uygulama içi doğrudan APK güncellemesi için izole FileProvider.
 * Diğer eklentilerin FileProvider kayıtlarıyla manifest çakışması yaşamamak için ayrı alt sınıf kullanılır.
 */
class ApkUpdateFileProvider : FileProvider()
