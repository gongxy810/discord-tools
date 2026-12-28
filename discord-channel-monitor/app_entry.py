"""Desktop entry point and offline smoke check for Discord Channel Monitor."""
import os
import sys

if "--smoke-test" in sys.argv:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PyQt6.QtWidgets import QApplication
    import win_glass
    from glass import EdgeTab, app_icon
    from ui_window import DiscordMessageCard, custom_message_toast

    app = QApplication([])
    message = {
        "id": "1", "guild_id": "10", "channel_id": "20", "timestamp": "2026-12-10T15:00:00+00:00",
        "content": "smoke", "author": {"id": "30", "username": "member"},
        "_source": "MEMBER", "_accent": "#3B82F6",
    }
    card = DiscordMessageCard(message)
    assert card.author_name == "member" and not card.grab().isNull()
    assert custom_message_toast(message)["author_name"] == "member"
    assert not EdgeTab().grab().isNull() and not app_icon().isNull()
    assert win_glass.apply(card) is False  # offscreen: native blur degrades silently
    from alert_parser import AlertBook
    book = AlertBook()
    book.ingest({"id": "1", "channel_id": "9", "content": "BTO $QQQ 720p 10/19 @0.70"})
    alert, kind = book.ingest({"id": "2", "channel_id": "9", "content": "$QQQ @1.40 from 0.70 | +100%"})
    assert kind == "updated" and alert.label == "$QQQ 720P" and alert.gain_text == "+100%"
    from favorites import FavoritesModel
    from ui_window import FavoriteChannelCard
    fav = FavoritesModel([{"channel_id": "1300000000000000001"}])
    fav.add_message({"id": "5", "channel_id": "1300000000000000001", "content": "Lotto 715P @ 50"})
    fav.add_message({"id": "6", "channel_id": "1300000000000000001", "content": "256% 2 baggs"})
    assert fav.pin("1300000000000000001")["id"] == "5"
    fav_card = FavoriteChannelCard("1300000000000000001")
    fav_card.set_data("#scout", None, fav.pin("1300000000000000001"), fav.feed("1300000000000000001"))
    assert not fav_card.grab().isNull()
    from alert_parser import classify_message
    assert classify_message({"content": "", "embeds": [{"title": "COMMENT", "description": "Watching 10m for entry now"}]}) == "comment"
    assert classify_message("I'm taking IWM 266p") == "entry" and classify_message("Stopped out at b/e") == "stop_out"
    import tempfile
    from image_cache import ImageCache, image_items
    from ui_window import ImageThumb, ThumbStrip
    with tempfile.TemporaryDirectory() as tmp:   # offline: no real download
        cache = ImageCache(cache_dir=tmp, fetch=lambda url: None)
        ImageThumb.cache = cache
        items = image_items({"attachments": [{"url": "https://x/a.png", "filename": "a.png"}]})
        strip = ThumbStrip(items)
        assert len(strip.thumbs) == 1 and not strip.grab().isNull()
        cache.shutdown()
        ImageThumb.cache = None
    import i18n
    assert set(i18n.STRINGS["en"]) == set(i18n.STRINGS["zh"]) == set(i18n.STRINGS["fr"])
    for code, expected in (("en", "Settings"), ("fr", "Paramètres"), ("zh", "设置")):
        i18n.set_language(code)
        assert i18n.tr("tip.settings") == expected
    import keyword_rules
    import mentions
    import signal_tools
    assert mentions.resolve_mentions("in <@&1300000000000000009>") == "in @role"
    assert signal_tools.extract_contract("BTO $QQQ 720p 10/19 @0.70") == "QQQ 720p"
    assert keyword_rules.KeywordRules().classify("gm all") == "noise"
    import sound_notifier
    assert all(os.path.isfile(sound_notifier.builtin_path(c)) for c in sound_notifier.BUILTIN_SOUNDS)
    assert len(sound_notifier.BUILTIN_SOUNDS) == 8
    assert sound_notifier.SoundNotifier().notify({}) is False      # offscreen: silent, no error
    print("SMOKE_OK: Qt, glass UI, message card, icon, blur fallback, options alert parser, favourite channels, signals, image thumbnails, languages zh/en/fr, 8 alert tones + per-row sounds, mentions / contracts / keyword rules")
else:
    from win_power import full_speed
    full_speed(True)                 # before the slow imports; main() hands it back after the start
    from ui_window import main
    main()
