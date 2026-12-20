(function () {
    'use strict';

    var tmdb = {
        name: 'santorr TMDB',
        version: '1.3.64',
        description: 'Прокси TMDB через свой сервер'
    };

    var SANTORR = __SANTORR_CFG__;
    var SANTORR_BASE = String(SANTORR.tsUrl || '').replace(/\/$/, '');

    // Interface language follows Lampa: Russian for ru/uk/be, English for everything else.
    var SANTORR_EN = (function () {
        try {
            var lang = String(Lampa.Storage.get('language', 'ru') || 'ru').toLowerCase();
            return ['ru', 'uk', 'be'].indexOf(lang) < 0;
        } catch (e) {
            return false;
        }
    })();

    function sT(ru, en) {
        return SANTORR_EN ? en : ru;
    }

    tmdb.description = sT('Прокси TMDB через свой сервер', 'TMDB proxy through your own server');

    (function () {
        var src = '';
        try {
            if (document.currentScript && document.currentScript.src) src = String(document.currentScript.src);
        } catch (e) {}
        if (!/\/tmdb\.js(\?|$)/.test(src)) {
            src = '';
            try {
                var list = Lampa.Storage.get('plugins', []);
                if (typeof list === 'string') list = JSON.parse(list);
                (Array.isArray(list) ? list : []).forEach(function (p) {
                    var url = String((p && typeof p === 'object' ? p.url : p) || '');
                    if (src || (p && p.status === 0)) return;
                    if (/:8880\/tmdb\.js(\?|$)/.test(url)) src = url;
                });
            } catch (e) {}
        }
        var m = /^(https?:\/\/[^\/?#]+)\/tmdb\.js(\?|$)/.exec(src);
        if (!m || !SANTORR_BASE || m[1] === SANTORR_BASE) return;
        ['jackettUrl', 'tsUrl', 'botUrl'].forEach(function (k) {
            var v = String(SANTORR[k] || '');
            if (v.indexOf(SANTORR_BASE) === 0) SANTORR[k] = m[1] + v.slice(SANTORR_BASE.length);
        });
    })();

    function santorrRebase(url) {
        var v = String(url || '');
        var base = String(SANTORR.tsUrl || '').replace(/\/$/, '');
        if (!SANTORR_BASE || base === SANTORR_BASE || v.indexOf(SANTORR_BASE) !== 0) return url;
        return base + v.slice(SANTORR_BASE.length);
    }

    function santorrBase() {
        return String(SANTORR.tsUrl || '').replace(/\/$/, '');
    }

    Lampa.TMDB.image = function (url) {
        var rel = String(url || '').replace(/^\//, '');
        if (Lampa.Storage.field('proxy_tmdb')) {
            return santorrBase() + '/tmdb-img/' + rel;
        }
        return Lampa.Utils.protocol() + 'image.tmdb.org/' + rel;
    };

    function santorrAdult() {
        var v = Lampa.Storage.get('santorr_adult', false);
        return v === true || v === 'true';
    }

    function withAdult(rel) {
        if (!santorrAdult() || !/^(search|discover)\//.test(rel)) return rel;
        if (/[?&]include_adult=/.test(rel)) return rel.replace(/([?&]include_adult=)[^&]*/, '$1true');
        return rel + (rel.indexOf('?') < 0 ? '?' : '&') + 'include_adult=true';
    }

    // 18+ is not written to Lampa's "Watch history". Erotica from TMDB collections has
    // no adult flag, so we remember the ids of cards from those lists.
    var ADULT_IDS_KEY = 'santorr_adult_ids';
    var ADULT_IDS_LIMIT = 4000;
    var EROTIC_LIST_URL = /[?&]with_keywords=256466(%7C|\||&|$)/i;

    function cardKey(card, tv) {
        if (!card || !card.id) return '';
        if (tv === undefined) {
            tv = card.media_type ? card.media_type === 'tv'
                : !!(card.name || card.original_name || card.first_air_date || card.number_of_seasons);
        }
        return (tv ? 't' : 'm') + card.id;
    }

    function adultIds() {
        var v = Lampa.Storage.get(ADULT_IDS_KEY, '[]');
        if (typeof v === 'string') {
            try { v = JSON.parse(v); } catch (e) { v = []; }
        }
        return Array.isArray(v) ? v : [];
    }

    function rememberAdultCards(cards, tv) {
        var ids = adultIds();
        var added = 0;
        cards.forEach(function (r) {
            var key = cardKey(r, r && r.media_type ? undefined : tv);
            if (key && ids.indexOf(key) < 0) {
                ids.push(key);
                added++;
            }
        });
        if (!added) return;
        if (ids.length > ADULT_IDS_LIMIT) ids = ids.slice(ids.length - ADULT_IDS_LIMIT);
        Lampa.Storage.set(ADULT_IDS_KEY, ids);
        setTimeout(cleanAdultHistory, 0);
    }

    function isAdultCard(card) {
        if (!card) return false;
        if (card.adult === true || card.adult === 'true') return true;
        // When saving a bookmark Lampa drops the adult field but keeps the
        // quality label that we put on adult cards
        if (card.release_quality === '18+') return true;
        if (card.santorrFeed || /^santorr-18-/.test(String(card.id))) return true;
        var key = cardKey(card);
        return !!key && adultIds().indexOf(key) >= 0;
    }

    var ADULT_CHECKED_KEY = 'santorr_adult_checked';
    var adultChecking = {};
    var adultRemoving = {};

    function storedList(name) {
        var v = Lampa.Storage.get(name, '[]');
        if (typeof v === 'string') {
            try { v = JSON.parse(v); } catch (e) { v = []; }
        }
        return Array.isArray(v) ? v : [];
    }

    // A card without marks (opened from search, or sitting in history for a long time):
    // ask TMDB once — the adult flag and erotica keywords.
    function verifyAdultCard(card, done) {
        done = done || function () {};
        var key = cardKey(card);
        if (!key || !/^\d+$/.test(String(card.id))) return done();
        if (card.source && card.source !== 'tmdb' && card.source !== 'cub') return done();
        if (isAdultCard(card)) return done();
        if (storedList(ADULT_CHECKED_KEY).indexOf(key) >= 0) return done();
        if (adultChecking[key]) {
            adultChecking[key].push(done);
            return;
        }
        adultChecking[key] = [done];
        function finish() {
            var waiters = adultChecking[key] || [];
            delete adultChecking[key];
            waiters.forEach(function (fn) { try { fn(); } catch (e) {} });
        }
        function markClean() {
            var seen = storedList(ADULT_CHECKED_KEY);
            if (seen.indexOf(key) < 0) seen.push(key);
            if (seen.length > ADULT_IDS_LIMIT) seen = seen.slice(seen.length - ADULT_IDS_LIMIT);
            Lampa.Storage.set(ADULT_CHECKED_KEY, seen);
        }
        var tv = key.charAt(0) === 't';
        var xhr = new XMLHttpRequest();
        xhr.open('GET', Lampa.TMDB.api((tv ? 'tv/' : 'movie/') + card.id +
            '?api_key=' + Lampa.TMDB.key() + '&append_to_response=keywords&language=ru'), true);
        xhr.timeout = 15000;
        xhr.onload = function () {
            // the card is not in TMDB — do not ask again
            if (xhr.status === 404) markClean();
            if (xhr.status !== 200) return finish();
            var full;
            try { full = JSON.parse(xhr.responseText); } catch (e) { return finish(); }
            if (!full || !full.id) return finish();
            var words = (full.keywords && (full.keywords.keywords || full.keywords.results)) || [];
            var erotic = '256466|155477|325693|190370'.split('|');
            var hit = full.adult === true || (santorrAdult() && words.some(function (w) {
                return w && erotic.indexOf(String(w.id)) >= 0;
            }));
            if (hit) rememberAdultCards([card], tv);
            else markClean();
            finish();
        };
        xhr.onerror = xhr.ontimeout = finish;
        xhr.send();
    }

    // The CUB account's "Watch history" is stored on the server, and there is no way to remove
    // a single entry from it — so we hide 18+ on the screen itself. Someone else's history
    // (friend_id) is filtered the same way.
    function historyCard(card) {
        var wh = card && card.watch_history;
        var m = wh && String(wh.card_id || '').match(/^(tv|movie)_(\d+)$/);
        if (!m) return card;
        return { id: card.id, media_type: m[1], source: card.source, adult: card.adult, release_quality: card.release_quality };
    }

    function guardAccountHistory() {
        var api = Lampa.Account && Lampa.Account.Api;
        if (!api || !api.watchHistory || api.__santorr18) return;
        api.__santorr18 = true;
        var orig = api.watchHistory;
        api.watchHistory = function (params, success, error) {
            return orig.call(this, params, function (data) {
                var list = (data && data.results) || [];
                var left = list.length;
                var sent = false;
                function out() {
                    if (sent) return;
                    sent = true;
                    try {
                        data.results = list.filter(function (c) { return !isAdultCard(historyCard(c)); });
                    } catch (e) {}
                    success(data);
                }
                if (!left) return out();
                setTimeout(out, 2500);
                list.forEach(function (c) {
                    verifyAdultCard(historyCard(c), function () {
                        if (--left <= 0) out();
                    });
                });
            }, error);
        };
    }

    function cleanAdultHistory() {
        try {
            if (!Lampa.Favorite || !Lampa.Favorite.get || !Lampa.Favorite.remove) return;
            var now = Date.now();
            (Lampa.Favorite.get({ type: 'history' }) || []).forEach(function (card) {
                if (!card) return;
                if (!isAdultCard(card)) {
                    verifyAdultCard(card);
                    return;
                }
                // with a CUB account the deletion goes to the server and the card stays in the
                // list for a while — do not send it a second time within a minute
                var id = String(card.id);
                if (adultRemoving[id] && now - adultRemoving[id] < 60000) return;
                adultRemoving[id] = now;
                Lampa.Favorite.remove('history', card);
            });
        } catch (e) {}
    }

    var adultCleanTimer = null;

    function scheduleAdultClean(ms) {
        clearTimeout(adultCleanTimer);
        adultCleanTimer = setTimeout(cleanAdultHistory, ms || 1500);
    }

    function guardAdultHistory() {
        if (!Lampa.Favorite || !Lampa.Favorite.add || Lampa.Favorite.__santorr18) return;
        Lampa.Favorite.__santorr18 = true;
        var origAdd = Lampa.Favorite.add;
        Lampa.Favorite.add = function (where, card) {
            if (where === 'history') {
                if (isAdultCard(card)) return;
                try { verifyAdultCard(card); } catch (e) {}
            }
            return origAdd.apply(this, arguments);
        };
        // CUB: "now watching" goes to the server and ends up in the account history
        try {
            if (Lampa.Socket && Lampa.Socket.send && !Lampa.Socket.__santorr18) {
                Lampa.Socket.__santorr18 = true;
                var origSend = Lampa.Socket.send;
                Lampa.Socket.send = function (method, data) {
                    var prm = method === 'watching' && data && data.params;
                    if (prm && prm.id && adultIds().indexOf((prm.method === 'tv' ? 't' : 'm') + prm.id) >= 0) return;
                    return origSend.apply(this, arguments);
                };
            }
        } catch (e) {}
        try { guardAccountHistory(); } catch (e) {}
        // CUB account bookmarks are loaded after startup
        cleanAdultHistory();
        [3000, 15000, 60000].forEach(function (ms) { setTimeout(cleanAdultHistory, ms); });
        if (Lampa.Listener) {
            Lampa.Listener.follow('state:changed', function (e) {
                if (e && e.target === 'favorite' && e.method !== 'remove') scheduleAdultClean();
            });
        }
    }

    function liftAdultCards(text, url) {
        var data;
        try {
            data = JSON.parse(text);
        } catch (e) {
            return text;
        }
        if (!data || !Array.isArray(data.results)) return text;
        var adult = [];
        var rest = [];
        data.results.forEach(function (r) {
            (r && r.adult ? adult : rest).push(r);
        });
        try {
            var tv = /\/3\/(search|discover)\/tv/.test(url || '');
            rememberAdultCards(EROTIC_LIST_URL.test(url || '') ? data.results : adult, tv);
        } catch (e) {}
        if (!adult.length) return text;
        adult.forEach(function (r) {
            r.release_quality = '18+';
        });
        data.results = adult.concat(rest);
        return JSON.stringify(data);
    }

    var ADULT_LIST_URL = /\/3\/(search|discover)\/[^?]*\?(.*&)?include_adult=true(&|$)/;
    var xhrTextDesc = Object.getOwnPropertyDescriptor(XMLHttpRequest.prototype, 'responseText');

    function watchAdultList(xhr, url) {
        if (!xhrTextDesc || !xhrTextDesc.get || !ADULT_LIST_URL.test(url)) return;
        var lifted = null;
        try {
            Object.defineProperty(xhr, 'responseText', {
                configurable: true,
                get: function () {
                    var text = xhrTextDesc.get.call(xhr);
                    if (xhr.readyState !== 4) return text;
                    if (lifted === null) lifted = liftAdultCards(text, url);
                    return lifted;
                }
            });
        } catch (e) {}
    }

    Lampa.TMDB.api = function (url) {
        var rel = withAdult(String(url || '').replace(/^\//, ''));
        if (Lampa.Storage.field('proxy_tmdb')) {
            return santorrBase() + '/tmdb-api/3/' + rel;
        }
        return Lampa.Utils.protocol() + 'api.themoviedb.org/3/' + rel;
    };

    Lampa.Settings.listener.follow('open', function (e) {
        if (e.name == 'tmdb') {
            e.body.find('[data-parent="proxy"]').remove();
        }
    });

    function isTv(movie) {
        if (!movie) return false;
        return !!(movie.first_air_date || movie.last_air_date || movie.number_of_seasons);
    }

    function movieYear(movie) {
        if (!movie || isTv(movie)) return '';
        var raw = ((movie.release_date || movie.first_air_date || '') + '').slice(0, 4);
        return /^\d{4}$/.test(raw) ? raw : '';
    }

    function movieSearch(movie) {
        if (!movie) return '';
        return String(movie.title || movie.name || movie.original_title || movie.original_name || '').trim();
    }

    function isBadQuery(q) {
        q = String(q == null ? '' : q).trim();
        return !q || q === 'undefined' || q === 'null' || /^undefined(\s|$)/i.test(q);
    }

    function cardYear(movie) {
        if (!movie) return '';
        var raw = ((movie.release_date || movie.first_air_date || '') + '').slice(0, 4);
        return /^\d{4}$/.test(raw) ? raw : '';
    }

    function refreshTvSeasons(movie, cb) {
        if (!movie || !isTv(movie) || !movie.id) {
            if (cb) cb(movie);
            return;
        }
        var xhr = new XMLHttpRequest();
        var url = (Lampa.TMDB && Lampa.TMDB.api)
            ? Lampa.TMDB.api('tv/' + movie.id + '?language=ru-RU')
            : santorrBase() + '/tmdb-api/3/tv/' + movie.id + '?language=ru-RU';
        xhr.open('GET', url, true);
        xhr.timeout = 12000;
        xhr.onload = function () {
            if (xhr.status >= 200 && xhr.status < 300) {
                try {
                    var full = JSON.parse(xhr.responseText);
                    if (full && full.id) {
                        movie.number_of_seasons = full.number_of_seasons;
                        if (full.seasons) movie.seasons = full.seasons;
                        if (full.last_episode_to_air) movie.last_episode_to_air = full.last_episode_to_air;
                        if (full.next_episode_to_air) movie.next_episode_to_air = full.next_episode_to_air;
                    }
                } catch (e) {}
            }
            if (cb) cb(movie);
        };
        xhr.onerror = function () { if (cb) cb(movie); };
        xhr.ontimeout = function () { if (cb) cb(movie); };
        xhr.send();
    }

    function torrentYearFilter(movie) {
        if (!movie || isTv(movie)) return '';
        return cardYear(movie);
    }

    function mergeTmdbSeasonHints(results, movie) {
        if (!results || !movie || !isTv(movie) || !movie.seasons || !movie.seasons.length) {
            return results;
        }
        var present = {};
        results.forEach(function (el) {
            var seasons = el.general && el.general.seasons;
            if (!seasons || !seasons.length) return;
            seasons.forEach(function (n) {
                present[String(n)] = true;
            });
        });
        var name = movieSearch(movie);
        movie.seasons.forEach(function (s) {
            var num = parseInt(s.season_number, 10);
            if (!num || num < 1) return;
            if (present[String(num)]) return;
            if (parseInt(s.episode_count, 10) === 0 && !s.air_date) return;
            results.push({
                Title: name + ' ' + num + 'x01',
                Size: 1,
                Seeders: 0,
                Tracker: '',
                general: { season: num, seasons: [num] },
                __santorrSeasonHint: true
            });
        });
        return results;
    }

    function dedupeQuery(q) {
        var parts = String(q || '').trim().split(/\s+/);
        var out = [];
        var seen = {};
        parts.forEach(function (p) {
            var k = p.toLowerCase().replace(/ё/g, 'е');
            if (!k || seen[k]) return;
            seen[k] = true;
            out.push(p);
        });
        return out.join(' ');
    }

    function withYear(query, year) {
        if (!query || !year) return query;
        if (/\b(?:19|20)\d{2}\b/.test(query)) return query;
        return query + ' ' + year;
    }

    function preferYear(results, year) {
        if (!results || !results.length || !year) return results;
        var y = parseInt(year, 10);
        var hit = [];
        var unknown = [];
        results.forEach(function (el) {
            var years = String(el.Title || '').match(/\b(?:19|20)\d{2}\b/g);
            if (!years || !years.length) {
                unknown.push(el);
                return;
            }
            var ok = years.some(function (v) {
                return Math.abs(parseInt(v, 10) - y) <= 1;
            });
            if (ok) hit.push(el);
        });
        var next = hit.concat(unknown);
        return next.length ? next : results;
    }

    function yearHitCount(results, year) {
        if (!results || !results.length || !year) return 0;
        var y = parseInt(year, 10);
        var n = 0;
        results.forEach(function (el) {
            var years = String(el.Title || '').match(/\b(?:19|20)\d{2}\b/g);
            if (!years) return;
            if (years.some(function (v) {
                return Math.abs(parseInt(v, 10) - y) <= 1;
            })) n += 1;
        });
        return n;
    }

    function stripYearTokens(s) {
        return normalizeText(s).replace(/\b(?:19|20)\d{2}\b/g, ' ').replace(/\s+/g, ' ').trim();
    }

    function cyrillicAltTitle(movie, currentSearch) {
        if (!movie) return '';
        var cur = stripYearTokens(currentSearch || movieSearch(movie));
        var alts = [movie.original_title, movie.original_name];
        for (var i = 0; i < alts.length; i++) {
            var t = String(alts[i] || '').trim();
            if (!t || !/[а-яё]/i.test(t)) continue;
            var n = stripYearTokens(t);
            if (!n || n === cur) continue;
            return t;
        }
        return '';
    }

    var SKIP_TOKEN = /^(web-?dl|webrip|web|dl|hdrip|bdrip|bluray|blu-?ray|hdtv|dvdrip|itunes|netflix|amzn|avc|hevc|x264|x265|h264|h265|10bit|hdr10|hdr|uhd|remux|proper|repack|internal|limited|extended|theatrical|unrated|directors?|cut|edition|version|dubbed|dub|sub|subs|rus|eng|multi|complete|season|сери[яи]|сезон|серия|aac|ac3|dts|atmos|truehd|dolby|vision|mp4|mkv|avi|ts|cam|tc|wp|hdtvrip|satrip|pdtv|screener|r5|3d|россия|russia|russian|ссср|ussr|\d{3,4}p|4k)$/i;
    var ARTICLE = /^(the|a|an|le|la|el|los|die|der|das)$/;

    function normalizeText(s) {
        return String(s || '')
            .toLowerCase()
            .replace(/ё/g, 'е')
            .replace(/щ/g, 'ш')
            .replace(/[^a-z0-9а-я]+/g, ' ')
            .replace(/\s+/g, ' ')
            .trim();
    }

    function meaningfulTokens(s) {
        return normalizeText(s).split(' ').filter(function (tok) {
            return tok && !ARTICLE.test(tok) && !SKIP_TOKEN.test(tok) && !/^(?:19|20)\d{2}$/.test(tok);
        });
    }

    function expectedTitles(movie) {
        var list = [];
        ['title', 'original_title', 'name', 'original_name'].forEach(function (key) {
            var toks = meaningfulTokens(movie[key]);
            if (toks.length) list.push(toks);
        });
        return list;
    }

    function torrentTitleNorm(torrentTitle) {
        return normalizeText(torrentTitle).replace(/^(сериал|фильм|the)\s+/, '');
    }

    function phraseInTitle(full, phrase) {
        if (!phrase) return false;
        var at = full.indexOf(phrase);
        while (at !== -1) {
            var end = at + phrase.length;
            var leftOk = at === 0 || full.charAt(at - 1) === ' ';
            var rightOk = end === full.length || full.charAt(end) === ' ';
            if (leftOk && rightOk) return true;
            at = full.indexOf(phrase, at + 1);
        }
        return false;
    }

    function titlePhrases(movie) {
        var seen = {};
        var out = [];
        expectedTitles(movie).forEach(function (exp) {
            var phrase = exp.join(' ');
            if (!phrase || seen[phrase]) return;
            seen[phrase] = true;
            out.push(phrase);
        });
        return out;
    }

    function titleMatchScore(torrentTitle, movie) {
        if (!movie) return 0;
        var full = torrentTitleNorm(torrentTitle);
        var hits = 0;
        titlePhrases(movie).forEach(function (phrase) {
            if (phraseInTitle(full, phrase)) hits++;
        });
        return hits;
    }

    function primaryPhrase(movie) {
        var toks = meaningfulTokens(movie && (movie.title || movie.name));
        return toks.length ? toks.join(' ') : '';
    }

    function origPhrase(movie) {
        return meaningfulTokens(movie.original_title || movie.original_name).join(' ');
    }

    function hasTitleConflict(full, movie) {
        if (!movie) return false;
        var orig = origPhrase(movie);
        var primary = primaryPhrase(movie);
        if (orig === 'clean' &&
            (phraseInTitle(full, 'dangerous') || phraseInTitle(full, 'опасный')) &&
            !phraseInTitle(full, 'clean')) {
            return true;
        }
        if (primary && !phraseInTitle(full, primary) &&
            (phraseInTitle(full, 'dangerous') || phraseInTitle(full, 'опасный')) &&
            orig === 'clean') {
            return true;
        }
        return false;
    }

    function titleTier(torrentTitle, movie) {
        if (!movie) return 0;
        var full = torrentTitleNorm(torrentTitle);
        if (hasTitleConflict(full, movie)) return 0;
        var score = titleMatchScore(torrentTitle, movie);
        if (!score) return 0;
        var primary = primaryPhrase(movie);
        var hasPrimary = primary && phraseInTitle(full, primary);
        var orig = origPhrase(movie);
        var hasOrig = orig && phraseInTitle(full, orig);
        if (hasPrimary && hasOrig) return 3;
        if (hasPrimary) return 2;
        return 1;
    }

    function titleMatches(torrentTitle, movie) {
        if (!expectedTitles(movie).length) return true;
        return titleTier(torrentTitle, movie) > 0;
    }

    function dropConflicts(results, movie) {
        if (!results || !movie) return results;
        var hasGood = results.some(function (el) {
            return titleTier(el.Title, movie) >= 2;
        });
        if (!hasGood) return results;
        return results.filter(function (el) {
            return titleTier(el.Title, movie) > 0;
        });
    }

    function preferTitle(results, movie) {
        if (!results || !results.length || !movie) return results;
        var next = results.filter(function (el) {
            return titleMatches(el.Title, movie);
        });
        return next.length ? next : results;
    }

    var NON_VIDEO_CAT = /^(audio|books|pc|xxx)$/i;
    var NON_VIDEO_TITLE = /\b(mp3|flac|alac|wav|ape|ogg|320\s*kbps|256\s*kbps|192\s*kbps|24\s*bit|hi-?res|discography|\[tracks\]|web-dl\s*tracks|hip-?hop|\bfb2\b|epub|djvu|mobi|аудиокнига|audiobook|lossy)\b/i;

    var ADULT_TITLE = /эроти|erotic|порн|porn|xxx|softcore|18\+/i;

    function isAdultRelease(el, movie) {
        if (movie && movie.adult) return true;
        if (el.__santorrAdult) return true;
        if (/^xxx$/i.test(String(el.CategoryDesc || '').trim())) return true;
        return ADULT_TITLE.test(String(el.Title || ''));
    }

    function markAdult(results, movie) {
        if (!results || !results.length || !santorrAdult()) return results;
        results.forEach(function (el) {
            if (isAdultRelease(el, movie)) el.__santorrAdult = true;
        });
        return results;
    }

    function isNonVideo(el) {
        var cat = String(el.CategoryDesc || '').trim();
        if (NON_VIDEO_CAT.test(cat) && !(santorrAdult() && /^xxx$/i.test(cat))) return true;
        var t = String(el.Title || '');
        if (NON_VIDEO_TITLE.test(t)) return true;
        if (/\b(mp3|flac)\b/i.test(t) && !/\b(mkv|mp4|avi|1080p|720p|2160p|bdrip|hdrip|web-?dl|hdtv|сезон|сери[яи])\b/i.test(t)) return true;
        return false;
    }

    function dropNonVideo(results) {
        if (!results || !results.length) return results;
        return results.filter(function (el) {
            return !isNonVideo(el);
        });
    }

    function isTrailer(el) {
        var t = String(el.Title || '');
        if (/трейлер|тизер/i.test(t)) return true;
        if (!/\b(official\s+)?(teaser\s+)?trailers?\b|\bteasers?\b/i.test(t)) return false;
        var n = sizeBytes(el);
        return !n || n < GB;
    }

    function dropTrailers(results) {
        if (!results || !results.length) return results;
        return results.filter(function (el) {
            return !isTrailer(el);
        });
    }

    var GB = 1073741824;
    var SIZE_MIN = 0.5 * GB;
    var SIZE_MAX = 6 * GB;
    var SIZE_TARGET = 1 * GB;

    var SIZE_DROP = 10 * GB;

    function sizeBytes(el) {
        var n = parseInt(el.Size, 10);
        return isNaN(n) ? 0 : n;
    }

    function dropHuge(results) {
        if (!results || !results.length) return results;
        var next = results.filter(function (el) {
            var n = sizeBytes(el);
            return !n || n <= SIZE_DROP;
        });
        return next.length ? next : results;
    }

    function preferResults(results, movie) {
        if (!results || !results.length) return results;
        var adultFirst = santorrAdult();
        return results.slice().sort(function (a, b) {
            if (adultFirst) {
                var adA = isAdultRelease(a, movie);
                var adB = isAdultRelease(b, movie);
                if (adA !== adB) return adA ? -1 : 1;
            }
            var titleA = titleTier(a.Title, movie);
            var titleB = titleTier(b.Title, movie);
            if (titleA !== titleB) return titleB - titleA;
            var seedA = releaseScore(a);
            var seedB = releaseScore(b);
            if (seedA !== seedB) return seedB - seedA;
            var sa = sizeBytes(a);
            var sb = sizeBytes(b);
            var aIn = sa >= SIZE_MIN && sa <= SIZE_MAX;
            var bIn = sb >= SIZE_MIN && sb <= SIZE_MAX;
            if (aIn !== bIn) return aIn ? -1 : 1;
            if (aIn && bIn) {
                var da = Math.abs(sa - SIZE_TARGET);
                var db = Math.abs(sb - SIZE_TARGET);
                if (da !== db) return da - db;
            }
            return sa - sb;
        });
    }

    function infoHash(el) {
        if (el.InfoHash) return String(el.InfoHash).toLowerCase();
        var src = el.MagnetUri || el.magnet || '';
        var m = String(src).match(/btih:([a-fA-F0-9]{32,40})/i);
        return m ? m[1].toLowerCase() : '';
    }

    function mergeKey(el) {
        var h = infoHash(el);
        if (h) return 'h:' + h;
        var size = parseInt(el.Size, 10) || 0;
        var title = normalizeText(el.Title || '').split(' ').slice(0, 5).join(' ');
        if (!size || !title) return '';
        return 's:' + size + ':' + title;
    }

    function magnetTrackers(uri) {
        var out = [];
        String(uri || '').replace(/[?&]tr=([^&]*)/g, function (_, t) {
            try {
                out.push(decodeURIComponent(t));
            } catch (e) {
                out.push(t);
            }
            return _;
        });
        return out;
    }

    function addMagnetTrackers(uri, trs) {
        if (!uri) return uri;
        var seen = {};
        magnetTrackers(uri).forEach(function (t) {
            seen[t] = true;
        });
        (trs || []).forEach(function (t) {
            if (!t || seen[t]) return;
            seen[t] = true;
            uri += (uri.indexOf('?') >= 0 ? '&' : '?') + 'tr=' + encodeURIComponent(t);
        });
        return uri;
    }

    var DEFAULT_TRACKERS = [
        'http://bt2.t-ru.org/ann?magnet',
        'http://bt.t-ru.org/ann?magnet',
        'http://bt3.t-ru.org/ann?magnet',
        'http://bt4.t-ru.org/ann?magnet',
        'http://bt02.nnm-club.cc:2710/announce',
        'http://tr1.torrent4me.com/ann',
        'http://tr1.tor4me.info/ann',
        'udp://tracker.torrent.eu.org:451/announce',
        'udp://open.stealth.si:80/announce',
        'udp://tracker.opentrackr.org:1337/announce',
        'udp://open.demonii.com:1337/announce',
        'udp://tracker-udp.gbitt.info:80/announce',
        'udp://explodie.org:6969/announce'
    ];

    function enrichMagnets(results) {
        if (!results || !results.length) return results;
        results.forEach(function (el) {
            var mag = el.MagnetUri || el.magnet || '';
            if (!mag) return;
            mag = mag.replace(/btih:([a-fA-F0-9]{40})/i, function (_, h) {
                return 'btih:' + h.toLowerCase();
            });
            el.MagnetUri = addMagnetTrackers(mag, DEFAULT_TRACKERS);
        });
        return results;
    }

    function hasLostfilmVoice(el) {
        var voices = el && el.info && el.info.voices;
        if (voices && voices.length) {
            for (var i = 0; i < voices.length; i++) {
                if (/lostfilm/i.test(String(voices[i]))) return true;
            }
        }
        return /lostfilm/i.test(String(el && el.Title || ''));
    }

    function tagLostfilmVoice(results) {
        if (!results || !results.length) return results;
        results.forEach(function (el) {
            if (!hasLostfilmVoice(el)) return;
            var names = String(el.Tracker || '')
                .split(',')
                .map(function (t) { return t.trim(); })
                .filter(Boolean);
            if (names.indexOf('lostfilm') === -1) names.push('lostfilm');
            el.Tracker = names.join(', ');
        });
        return results;
    }

    function resultKey(el) {
        var hash = magnetHash(el && (el.MagnetUri || el.Link));
        if (hash) return 'h:' + hash;
        return 't:' + normalizeText(el && el.Title) + '|' + sizeBytes(el);
    }

    function mergeResults(primary, extra) {
        var seen = {};
        primary.forEach(function (el) {
            seen[resultKey(el)] = true;
        });
        extra.forEach(function (el) {
            var key = resultKey(el);
            if (seen[key]) return;
            seen[key] = true;
            primary.push(el);
        });
        return primary;
    }

    function mergeSameRelease(results) {
        if (!results || !results.length) return results;
        var map = {};
        var extra = [];
        results.forEach(function (el) {
            var key = mergeKey(el);
            if (!key) {
                extra.push(el);
                return;
            }
            if (!map[key]) {
                map[key] = el;
                return;
            }
            var prev = map[key];
            var names = String(prev.Tracker || '')
                .split(',')
                .map(function (t) { return t.trim(); })
                .filter(Boolean);
            String(el.Tracker || '').split(',').forEach(function (t) {
                t = t.trim();
                if (t && names.indexOf(t) === -1) names.push(t);
            });
            var seedPrev = parseInt(prev.Seeders, 10) || 0;
            var seedEl = parseInt(el.Seeders, 10) || 0;
            var best = seedEl > seedPrev ? el : prev;
            var allTr = magnetTrackers(prev.MagnetUri).concat(magnetTrackers(el.MagnetUri));
            prev.Tracker = names.join(', ');
            prev.Seeders = Math.max(seedPrev, seedEl);
            prev.Peers = Math.max(parseInt(prev.Peers, 10) || 0, parseInt(el.Peers, 10) || 0);
            prev.Title = best.Title || prev.Title;
            prev.Link = best.Link || prev.Link || el.Link;
            prev.MagnetUri = best.MagnetUri || '';
            if (prev.MagnetUri) prev.MagnetUri = addMagnetTrackers(prev.MagnetUri, allTr);
            if (!prev.MagnetUri && el.MagnetUri && seedEl <= seedPrev) {
                prev.MagnetUri = addMagnetTrackers(el.MagnetUri, allTr);
            }
        });
        var merged = [];
        Object.keys(map).forEach(function (k) {
            merged.push(map[k]);
        });
        return merged.concat(extra);
    }

    function patchJackettUrl(url) {
        if (typeof url !== 'string' || url.indexOf('/api/v2.0/indexers/') === -1) return url;
        url = url.replace(/([?&])Category(?:%5B%5D|\[\])?=[^&]*/gi, function (_, sep) {
            return sep === '?' ? '?' : '';
        });
        url = url.replace(/\?&/, '?').replace(/&&+/g, '&').replace(/\?$/, '').replace(/&$/, '');
        var serial = /[?&]is_serial=2(?:&|$)/.test(url);
        url = url.replace(/([?&]Query=)([^&]*)/, function (m, prefix, q) {
            var decoded = '';
            try {
                decoded = decodeURIComponent(String(q || '').replace(/\+/g, ' '));
            } catch (e) {
                decoded = q;
            }
            if (isBadQuery(decoded)) {
                var tm = url.match(/[?&]title=([^&]*)/);
                if (tm) {
                    try {
                        decoded = decodeURIComponent(tm[1].replace(/\+/g, ' '));
                    } catch (e2) {
                        decoded = tm[1];
                    }
                } else {
                    decoded = '';
                }
            }
            decoded = dedupeQuery(decoded);
            var ym = url.match(/[?&]year=(\d{4})/);
            if (ym && ym[1] !== '0000' && !serial) decoded = withYear(decoded, ym[1]);
            return prefix + encodeURIComponent(decoded);
        });
        return url;
    }

    var xhrOpen = XMLHttpRequest.prototype.open;
    XMLHttpRequest.prototype.open = function (method, url) {
        if (typeof url === 'string') {
            arguments[1] = patchJackettUrl(url);
            if (santorrAdult()) watchAdultList(this, url);
        }
        return xhrOpen.apply(this, arguments);
    };

    var ADULT_WAIT_MS = 25000;

    function fetchAdultReleases(query, cb) {
        var xhr = new XMLHttpRequest();
        var done = false;
        function finish(list) {
            if (done) return;
            done = true;
            cb(list || []);
        }
        xhr.open('GET', santorrBase() + '/j18?Query=' + encodeURIComponent(query), true);
        xhr.timeout = ADULT_WAIT_MS;
        xhr.onload = function () {
            var list = [];
            if (xhr.status >= 200 && xhr.status < 300) {
                try {
                    list = JSON.parse(xhr.responseText).Results || [];
                } catch (e) {}
            }
            finish(list);
        };
        xhr.onerror = function () { finish([]); };
        xhr.ontimeout = function () { finish([]); };
        xhr.send();
    }

    function startAdultSearch(params, searchNoYear) {
        if (!santorrAdult() || !params) return null;
        var movie = params.movie || {};
        var queries = [];
        [searchNoYear, movie.original_title, movie.original_name].forEach(function (q) {
            q = String(q || '').trim();
            if (!q || isBadQuery(q)) return;
            if (queries.some(function (x) { return normalizeText(x) === normalizeText(q); })) return;
            queries.push(q);
        });
        var state = { done: !queries.length, results: [], waiters: [], left: queries.length };
        queries.forEach(function (q) {
            fetchAdultReleases(q, function (list) {
                state.results = state.results.concat(list);
                if (--state.left > 0) return;
                state.done = true;
                var w = state.waiters;
                state.waiters = [];
                w.forEach(function (f) { f(); });
            });
        });
        return state;
    }

    function addAdultReleases(state, data, movie, cb) {
        var have = (data && data.Results && data.Results.length) || 0;
        if (!state || !(movie && movie.adult) && have > 0) return cb(data);
        function merge() {
            var extra = dropTrailers(state.results.slice());
            var matched = extra.filter(function (el) {
                return titleMatches(el.Title, movie);
            });
            if (matched.length || !(movie && movie.adult)) extra = matched;
            if (!extra.length) return cb(data);
            extra.forEach(function (el) { el.__santorrAdult = true; });
            if (!data) data = {};
            data.Results = mergeResults(data.Results || [], extra);
            cb(data);
        }
        if (state.done) return merge();
        var fired = false;
        var timer = setTimeout(function () {
            if (fired) return;
            fired = true;
            cb(data);
        }, ADULT_WAIT_MS);
        state.waiters.push(function () {
            if (fired) return;
            fired = true;
            clearTimeout(timer);
            merge();
        });
    }

    function adultFeed(list, feed) {
        var U = Lampa.Utils || {};
        var out = dropTrailers(list.filter(function (el) {
            return el && el.Title && (parseInt(el.Seeders, 10) || 0) > 0;
        }));
        out.forEach(function (el) {
            el.Title = String(el.Title).split('\n')[0].trim();
            el.__santorrAdult = true;
            el.PublisTime = U.strToTime ? U.strToTime(el.PublishDate) : Date.parse(el.PublishDate) || 0;
            if (U.hash) el.hash = U.hash(el.Title);
            if (U.bytesToSize) el.size = U.bytesToSize(el.Size);
        });
        out = mergeResults([], out);
        out.sort(function (a, b) {
            if (feed === 'new') return (b.PublisTime || 0) - (a.PublisTime || 0);
            return (parseInt(b.Seeders, 10) || 0) - (parseInt(a.Seeders, 10) || 0);
        });
        return enrichMagnets(out);
    }

    if (Lampa.Parser && Lampa.Parser.get && !Lampa.Parser.get.__santorr) {
        var origGet = Lampa.Parser.get;
        Lampa.Parser.get = function (params, ok, fail) {
            var year = movieYear(params && params.movie);
            var searchNoYear = '';
            if (params) {
                if (isBadQuery(params.search)) params.search = movieSearch(params.movie);
                params.search = dedupeQuery(params.search);
                searchNoYear = params.search;
                if (year && params.search && !params.from_search && !params.clarification) {
                    params.search = withYear(params.search, year);
                }
            }
            var yearApplied = !!(params && params.search !== searchNoYear);
            var feed = params && params.movie && params.movie.santorrFeed;
            if (feed) {
                Lampa.Storage.set('torrents_sort', feed === 'new' ? 'PublisTime' : 'Seeders');
                fetchAdultReleases('', function (list) {
                    ok({ Results: adultFeed(list, feed) });
                });
                return;
            }
            if (Lampa.Storage.get('torrents_sort', 'Seeders') === 'PublisTime') {
                Lampa.Storage.set('torrents_sort', 'Seeders');
            }
            var adultSearch = startAdultSearch(params, searchNoYear);

            function addAltTitleResults(data, next) {
                var have = (data && data.Results && data.Results.length) || 0;
                if (have >= SPARSE_RESULTS || !params) return next(data);
                var movie = params.movie || {};
                var alt = String(movie.original_title || movie.original_name || '').trim();
                if (!alt || normalizeText(alt) === normalizeText(searchNoYear)) return next(data);
                var bare = bareParams();
                bare.search = alt;
                origGet(bare, function (extra) {
                    applyDrops(extra);
                    if (data && data.Results && extra && extra.Results) {
                        data.Results = mergeResults(data.Results, extra.Results);
                    }
                    next(data);
                }, function () {
                    next(data);
                });
            }

            function applyDrops(data) {
                if (data && data.Results) {
                    data.Results = dropNonVideo(data.Results);
                    data.Results = dropTrailers(data.Results);
                }
                return data;
            }

            function bareParams() {
                var bare = {};
                for (var k in params) {
                    if (!Object.prototype.hasOwnProperty.call(params, k)) continue;
                    if (String(k).indexOf('__') === 0) continue;
                    bare[k] = params[k];
                }
                return bare;
            }

            function yearlessMovie(movie) {
                if (!movie) return movie;
                var copy = {};
                for (var k in movie) {
                    if (!Object.prototype.hasOwnProperty.call(movie, k)) continue;
                    copy[k] = movie[k];
                }
                delete copy.release_date;
                delete copy.first_air_date;
                delete copy.year;
                return copy;
            }

            function addYearlessResults(data, next) {
                if (!yearApplied || !searchNoYear) return next(data);
                var bare = bareParams();
                bare.search = searchNoYear;
                bare.movie = yearlessMovie(params.movie);
                delete bare.year;
                origGet(bare, function (extra) {
                    applyDrops(extra);
                    if (data && data.Results && extra && extra.Results) {
                        data.Results = mergeResults(data.Results, extra.Results);
                    }
                    next(data);
                }, function () {
                    next(data);
                });
            }

            function finish(data) {
                addAdultReleases(adultSearch, data, params && params.movie, finishList);
            }

            function finishList(data) {
                if (data && data.Results) {
                    if (params && !params.clarification) {
                        var yfilter = torrentYearFilter(params.movie);
                        if (yfilter) data.Results = preferYear(data.Results, yfilter);
                        data.Results = preferTitle(data.Results, params.movie);
                        data.Results = dropConflicts(data.Results, params.movie);
                        if (!isTv(params.movie)) data.Results = dropHuge(data.Results);
                        data.Results = mergeSameRelease(data.Results);
                        data.Results = applyLivePeers(data.Results);
                        lastTorrentMovie = params.movie;
                        if (isTv(params.movie)) syncWatchHistory(params.movie);
                        data.Results = preferResults(data.Results, params.movie);
                        data.Results = markAdult(data.Results, params.movie);
                        if (isTv(params.movie)) {
                            data.Results = mergeTmdbSeasonHints(data.Results, params.movie);
                        }
                        armListBusy();
                    }
                    data.Results = enrichMagnets(data.Results);
                    data.Results = tagLostfilmVoice(data.Results);
                    prefetchResults(data.Results, params && params.__santorrTop);
                }
                ok(data);
            }

            function startSearch() {
            origGet(params, function (raw) {
                applyDrops(raw);
                addYearlessResults(raw, function (withBare) {
                  addAltTitleResults(withBare, function (data) {
                    var yfilter = params && !params.clarification ? torrentYearFilter(params.movie) : '';
                    var alt = '';
                    if (yfilter && yearHitCount((data && data.Results) || [], yfilter) === 0) {
                        alt = cyrillicAltTitle(params.movie, params.search);
                    }
                    if (!alt) {
                        finish(data);
                        return;
                    }
                    var retry = bareParams();
                    retry.search = withYear(dedupeQuery(alt), yfilter);
                    origGet(retry, function (data2) {
                        applyDrops(data2);
                        if (yearHitCount((data2 && data2.Results) || [], yfilter) === 0) {
                            finish(data);
                            return;
                        }
                        finish(data2);
                    }, function () {
                        finish(data);
                    });
                  });
                });
            }, fail);
            }

            if (params && params.movie && isTv(params.movie)) {
                refreshTvSeasons(params.movie, startSearch);
                return;
            }
            startSearch();
        };
        Lampa.Parser.get.__santorr = true;
    }

    if (Lampa.Storage) {
        Lampa.Storage.set('source', 'tmdb');
        Lampa.Storage.set('proxy_tmdb', true);
        Lampa.Storage.set('parser_use', true);
        Lampa.Storage.set('parser_torrent_type', 'jackett');
        Lampa.Storage.set('parser_use_link', 'one');
        Lampa.Storage.set('jackett_url', SANTORR.jackettUrl);
        Lampa.Storage.set('jackett_key', SANTORR.jackettKey);
        Lampa.Storage.set('jackett_interview', false);
        Lampa.Storage.set('parse_lang', 'ru');
        Lampa.Storage.set('parse_in_search', false);
        Lampa.Storage.set('parse_timeout', '5');
        Lampa.Storage.set('torrents_sort', 'Seeders');
        Lampa.Storage.set('torrserver_url', SANTORR.tsUrl);
        Lampa.Storage.set('torrserver_use_link', 'one');
        Lampa.Storage.set('torrserver_auth', false);
        Lampa.Storage.set('torrserver_savedb', true);
        Lampa.Storage.set('internal_torrclient', true);
        // TMDB data language is a separate Lampa setting with Russian as the default.
        // Lampa syncs it with the interface language only when the language is picked
        // in its own dialog, so on a non-Russian interface titles may stay Russian.
        // Fix it once per device; after that the user's own choice is left alone.
        if (SANTORR_EN && !Lampa.Storage.get('santorr_tmdb_lang_done', false)) {
            Lampa.Storage.set('santorr_tmdb_lang_done', true);
            if (Lampa.Storage.get('tmdb_lang', 'ru') === 'ru') {
                Lampa.Storage.set('tmdb_lang', String(Lampa.Storage.get('language', 'en') || 'en'));
            }
        }
    }

    var prefetchSeen = {};
    var fileWaiters = {};
    var waitSeq = 0;
    var peerCache = {};
    var peerNodes = {};
    var resortTimer = null;
    var resortLockedFor = null;
    var lastTorrentMovie = null;
    var PEER_TTL = 45 * 60 * 1000;
    var SPARSE_RESULTS = 10;
    var GOOD_PEERS = 10;
    var AIM_SIZE = 2 * 1024 * 1024 * 1024;
    var LIST_BUSY_MS = 2000;
    var pendingListBusy = false;
    var listBusyShown = false;
    var listBusyHideTimer = null;
    var listBusyOverlay = null;
    var listResortReadyTimer = null;
    var listResortAttempts = 0;

    function tsBaseUrl() {
        return String(SANTORR.tsUrl || (Lampa.Storage && Lampa.Storage.field('torrserver_url')) || '').replace(/\/$/, '');
    }

    function magnetHash(link) {
        var m = String(link || '').match(/btih:([a-f0-9]{40})/i);
        return m ? m[1].toLowerCase() : '';
    }

    function tsPost(body, cb) {
        var xhr = new XMLHttpRequest();
        xhr.open('POST', tsBaseUrl() + '/torrents', true);
        xhr.setRequestHeader('Content-Type', 'application/json');
        xhr.timeout = 20000;
        xhr.onload = function () {
            if (xhr.status === 404 && body && body.action === 'get') {
                cb(null, null);
                return;
            }
            if (xhr.status >= 200 && xhr.status < 300) {
                try {
                    cb(JSON.parse(xhr.responseText || 'null'), null);
                } catch (e) {
                    cb(null, e);
                }
            } else {
                cb(null, new Error('http ' + xhr.status));
            }
        };
        xhr.onerror = function () {
            cb(null, new Error('network'));
        };
        xhr.send(JSON.stringify(body));
    }

    function torrentReady(json) {
        return !!(json && json.file_stats && json.file_stats.length);
    }

    function livePeers(el) {
        var hash = magnetHash(el && (el.MagnetUri || el.Link));
        var hit = hash && peerCache[hash];
        if (!hit || Date.now() - hit.at > PEER_TTL) return null;
        return hit.peers > 0 ? hit.peers : null;
    }

    function releaseScore(el) {
        var live = livePeers(el);
        return live === null ? (parseInt(el.Seeders, 10) || 0) : live;
    }

    function applyLivePeers(results) {
        if (!results || !results.length) return results;
        results.forEach(function (el) {
            var live = livePeers(el);
            if (live !== null) el.Seeders = live;
        });
        return results;
    }

    function probePeers(hash, rounds) {
        var left = rounds || 6;
        function tick() {
            tsPost({ action: 'get', hash: hash }, function (json) {
                if (json) {
                    var n = json.active_peers || json.total_peers || 0;
                    var prev = peerCache[hash];
                    if (!prev || n >= prev.peers) peerCache[hash] = { peers: n, at: Date.now() };
                    paintLivePeers(hash);
                }
                if (--left > 0) setTimeout(tick, 5000);
            });
        }
        setTimeout(tick, 3000);
    }

    function playerBusy() {
        try {
            if (Lampa.Player && Lampa.Player.playing && Lampa.Player.playing()) return true;
            var act = Lampa.Activity && Lampa.Activity.active && Lampa.Activity.active();
            if (act && (act.component === 'player' || act.name === 'player')) return true;
        } catch (e) {}
        return false;
    }

    function prefetchTorrent(el) {
        if (!el) return;
        var seeds = parseInt(el.Seeders, 10) || 0;
        if (seeds <= 0 && livePeers(el) === null) return;
        var link = el.MagnetUri || el.Link;
        var hash = magnetHash(link);
        if (!link || !hash || prefetchSeen[hash]) return;
        prefetchSeen[hash] = true;
        tsPost({ action: 'get', hash: hash }, function (json) {
            if (torrentReady(json)) {
                probePeers(hash, 3);
                return;
            }
            tsPost({
                action: 'add',
                link: link,
                title: '[LAMPA] ' + String(el.Title || el.title || '').slice(0, 120),
                save_to_db: false,
                category: 'movie'
            }, function () {
                probePeers(hash, 6);
            });
        });
    }

    function prefetchResults(results, top) {
        if (!results || !results.length) return;
        var n = Math.min(top || 3, results.length);
        for (var i = 0; i < n; i++) prefetchTorrent(results[i]);
    }

    function warmOnCardOpen(movie) {
        if (!movie || !Lampa.Parser || !Lampa.Parser.get) return;
        if (playerBusy()) return;
        var title = movieSearch(movie);
        if (!title) return;
        try {
            Lampa.Parser.get({
                movie: movie,
                search: title,
                __santorrTop: 3
            }, function () {}, function () {});
        } catch (e) {}
    }

    function showWaitStatus(json, waited) {
        try {
            if (waited < 3000) return;
            var host = document.querySelector('.modal__body') ||
                document.querySelector('.modal__content') ||
                document.querySelector('.modal');
            if (!host) return;
            var box = document.getElementById('santorr-wait');
            if (!box) {
                box = document.createElement('div');
                box.id = 'santorr-wait';
                box.style.cssText = 'text-align:center;margin:1em 0 .2em;font-size:1.1em;line-height:1.5;color:rgba(255,255,255,.75)';
                host.appendChild(box);
            }
            var peers = (json && (json.active_peers || json.total_peers)) || 0;
            box.textContent = sT('Получаю метаданные с трекеров — ', 'Getting metadata from trackers — ') +
                Math.round(waited / 1000) + sT(' с', ' s') +
                (peers ? sT(', пиров: ', ', peers: ') + peers : sT(', пиры ещё не найдены', ', no peers found yet'));
        } catch (e) {}
    }

    function clearWaitStatus() {
        try {
            var box = document.getElementById('santorr-wait');
            if (box && box.parentNode) box.parentNode.removeChild(box);
        } catch (e) {}
    }

    function patchTorrserver() {
        if (!Lampa.Torserver || Lampa.Torserver.__santorr) return;
        Lampa.Torserver.__santorr = true;
        var origHash = Lampa.Torserver.hash;

        Lampa.Torserver.hash = function (object, success, fail) {
            var link = object && object.link;
            var hash = magnetHash(link);
            if (!hash) {
                origHash(object, success, fail);
                return;
            }
            tsPost({ action: 'get', hash: hash }, function (json) {
                if (torrentReady(json)) {
                    success({ hash: json.hash || hash });
                    return;
                }
                origHash(object, success, fail);
            });
        };

        Lampa.Torserver.files = function (hash, success, fail) {
            if (fileWaiters[hash]) {
                fileWaiters[hash].push({ success: success, fail: fail });
                return;
            }
            fileWaiters[hash] = [{ success: success, fail: fail }];
            var started = Date.now();
            var mine = ++waitSeq;

            function done(key, json, err) {
                var waiters = fileWaiters[hash] || [];
                delete fileWaiters[hash];
                if (mine === waitSeq) clearWaitStatus();
                waiters.forEach(function (w) {
                    if (key === 'success' && w.success) w.success(json);
                    if (key === 'fail' && w.fail) w.fail(err);
                });
            }

            function poll() {
                tsPost({ action: 'get', hash: hash }, function (json, err) {
                    if (!fileWaiters[hash]) return;
                    if (mine !== waitSeq) {
                        delete fileWaiters[hash];
                        return;
                    }
                    if (torrentReady(json)) {
                        done('success', json);
                        return;
                    }
                    var waited = Date.now() - started;
                    if (waited > 120000) {
                        done('fail', null, err || new Error('timeout'));
                        return;
                    }
                    showWaitStatus(json, waited);
                    setTimeout(poll, waited < 10000 ? 400 : 1000);
                });
            }
            poll();
        };
    }

    function botBaseUrl() {
        return String((SANTORR && SANTORR.botUrl) || '').replace(/\/$/, '');
    }

    function santorrDeviceId() {
        if (!Lampa.Storage) return 'anon';
        var id = Lampa.Storage.get('santorr_device_id', '');
        if (!id) {
            id = Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
            Lampa.Storage.set('santorr_device_id', id);
        }
        return String(id);
    }

    function santorrDeviceName() {
        var ua = navigator.userAgent || '';
        if (/SHIELD/i.test(ua)) return 'Shield';
        if (/Macintosh|Mac OS X/i.test(ua)) return 'Mac';
        if (Lampa.Platform) {
            if (Lampa.Platform.macOS && Lampa.Platform.macOS()) return 'Mac';
            if (Lampa.Platform.tv && Lampa.Platform.tv()) return 'TV';
            if (Lampa.Platform.is && Lampa.Platform.is('android')) return 'Android';
        }
        return 'Lampa';
    }

    function botXhr(method, path, body, cb) {
        if (!botBaseUrl() || !SANTORR.botToken) return;
        var xhr = new XMLHttpRequest();
        xhr.open(method, botBaseUrl() + path, true);
        xhr.setRequestHeader('X-Santorr-Token', SANTORR.botToken);
        xhr.timeout = 8000;
        xhr.onload = function () {
            if (!cb) return;
            if (xhr.status < 200 || xhr.status >= 300) {
                cb(null);
                return;
            }
            try {
                cb(JSON.parse(xhr.responseText || '{}'));
            } catch (e) {
                cb(null);
            }
        };
        xhr.onerror = function () {
            if (cb) cb(null);
        };
        if (body) {
            xhr.setRequestHeader('Content-Type', 'application/json');
            xhr.send(JSON.stringify(body));
        } else {
            xhr.send();
        }
    }

    function slimMovieForBot(movie) {
        if (!movie) return {};
        return {
            id: movie.id,
            title: movie.title,
            name: movie.name,
            original_title: movie.original_title,
            original_name: movie.original_name,
            poster_path: movie.poster_path,
            backdrop_path: movie.backdrop_path,
            first_air_date: movie.first_air_date,
            release_date: movie.release_date,
            number_of_seasons: movie.number_of_seasons,
            media_type: movie.name ? 'tv' : 'movie',
            source: movie.source || 'tmdb'
        };
    }

    function playerProgress(data) {
        var tl = data && data.timeline;
        if (!tl) return null;
        return {
            time: tl.time || 0,
            duration: tl.duration || 0,
            percent: tl.percent || 0
        };
    }

    function reportNowPlaying(movie, season, episode, release, progress) {
        if (!movie || isAdultCard(movie)) return;
        var body = {
            device: santorrDeviceId(),
            name: santorrDeviceName(),
            movie: slimMovieForBot(movie),
            season: season || 0,
            episode: episode || 0,
            release: release || '',
            title: movie.title || movie.name || ''
        };
        if (progress) {
            body.position = progress.time || 0;
            body.duration = progress.duration || 0;
            body.percent = progress.percent || 0;
        }
        botXhr('POST', '/api/now', body);
    }

    var SANTORR_PLAYLIST_LIMIT = 40;

    function trimExternalPlaylist(data) {
        try {
            if (!data || !Array.isArray(data.playlist) || data.playlist.length <= SANTORR_PLAYLIST_LIMIT) return;
            var idx = -1;
            for (var i = 0; i < data.playlist.length; i++) {
                var item = data.playlist[i];
                if (!item) continue;
                if (data.url && item.url === data.url) { idx = i; break; }
                if (data.season && data.episode && item.season === data.season && item.episode === data.episode) { idx = i; break; }
            }
            if (idx === -1) idx = 0;
            var half = Math.floor(SANTORR_PLAYLIST_LIMIT / 2);
            var from = Math.max(0, Math.min(idx - half, data.playlist.length - SANTORR_PLAYLIST_LIMIT));
            data.playlist = data.playlist.slice(from, from + SANTORR_PLAYLIST_LIMIT);
        } catch (e) {}
    }

    function bootSantorrPlayerReport() {
        if (!Lampa.Player || !Lampa.Player.listener || Lampa.Player.listener.__santorrNow) return;
        Lampa.Player.listener.__santorrNow = true;
        Lampa.Player.listener.follow('create', function (e) {
            trimExternalPlaylist(e && e.data);
        });
        var cur = null;
        var lastSent = 0;
        function send(force) {
            if (!cur || !cur.movie) return;
            var now = Date.now();
            if (!force && now - lastSent < 30000) return;
            lastSent = now;
            reportNowPlaying(cur.movie, cur.season, cur.episode, cur.release, cur.progress);
        }
        Lampa.Player.listener.follow('start', function (data) {
            if (!data) return;
            var movie = data.movie || data.card;
            if (!movie) return;
            cur = {
                movie: movie,
                season: data.season,
                episode: data.episode,
                release: data.title || data.path || '',
                progress: playerProgress(data)
            };
            send(true);
        });
        Lampa.Player.listener.follow('timeupdate', function (data) {
            if (!cur || !data) return;
            cur.progress = playerProgress(data) || cur.progress;
            send(false);
        });
        Lampa.Player.listener.follow('destroy', function () {
            cur = null;
        });
    }

    function runBotPlay(cmd) {
        if (!cmd || cmd.action !== 'play') return;
        var movie = cmd.movie || {};
        if (Lampa.Noty) Lampa.Noty.show(sT('santorr: запуск из Telegram', 'santorr: started from Telegram'));
        if (cmd.season && cmd.episode && movie.id) {
            writeSantorrWatch(movie, cmd.season, cmd.episode);
        }
        if (movie.id && Lampa.Activity && Lampa.Activity.push) {
            Lampa.Activity.push({
                url: '',
                title: movie.title || movie.name || '',
                component: 'full',
                id: movie.id,
                method: movie.name ? 'tv' : 'movie',
                card: movie,
                source: movie.source || 'tmdb'
            });
        }
        if ((cmd.magnet || cmd.link) && Lampa.Torrent && Lampa.Torrent.start) {
            setTimeout(function () {
                Lampa.Torrent.start({
                    title: cmd.release_title || movie.title || movie.name,
                    Title: cmd.release_title || movie.title || movie.name,
                    MagnetUri: cmd.magnet,
                    Link: cmd.link,
                    poster: santorrRebase(cmd.poster),
                    Poster: santorrRebase(cmd.poster)
                }, movie);
            }, 900);
        }
    }

    function pollBotPlay() {
        if (!botBaseUrl() || !SANTORR.botToken) return;
        var q = '/api/poll?device=' + encodeURIComponent(santorrDeviceId()) +
            '&name=' + encodeURIComponent(santorrDeviceName()) +
            '&v=' + encodeURIComponent(tmdb.version);
        botXhr('GET', q, null, function (cmd) {
            if (cmd && cmd.action) runBotPlay(cmd);
        });
    }

    function bootSantorrBot() {
        bootSantorrPlayerReport();
        if (Lampa.Listener && !Lampa.Listener.__santorrBot) {
            Lampa.Listener.__santorrBot = true;
            pollBotPlay();
            setInterval(pollBotPlay, 4000);
            syncWatchToBot();
            setInterval(syncWatchToBot, 180000);
        }
    }

    var EROTIC_KEYWORDS = '256466|155477|325693|190370';

    function openAdultFeed(feed, title) {
        Lampa.Activity.push({
            url: '',
            title: title,
            component: 'torrents',
            search: title,
            search_one: title,
            search_two: '',
            movie: {
                id: 'santorr-18-' + feed,
                title: title,
                original_title: '',
                adult: true,
                santorrFeed: feed
            },
            page: 1
        });
    }

    function openErotic(title, sort, filter) {
        Lampa.Activity.push({
            url: 'discover/movie',
            title: title,
            component: 'category_full',
            source: 'tmdb',
            keywords: EROTIC_KEYWORDS,
            sort_by: sort,
            filter: filter || {},
            page: 1
        });
    }

    function showAdultMenu() {
        var today = new Date().toISOString().slice(0, 10);
        Lampa.Select.show({
            title: '18+',
            items: [
                { title: sT('Свежие раздачи', 'Fresh torrents'), subtitle: sT('Новое на порно-трекерах', 'New on adult trackers'), run: function () { openAdultFeed('new', sT('18+: свежие раздачи', '18+: fresh torrents')); } },
                { title: sT('Топ раздач', 'Top torrents'), subtitle: sT('Больше всего сидов сейчас', 'Most seeders right now'), run: function () { openAdultFeed('top', sT('18+: топ раздач', '18+: top torrents')); } },
                { title: sT('Эротика: популярное', 'Erotica: popular'), run: function () { openErotic(sT('Эротика: популярное', 'Erotica: popular'), 'popularity.desc'); } },
                { title: sT('Эротика: лучшее', 'Erotica: best'), subtitle: sT('По рейтингу TMDB', 'By TMDB rating'), run: function () { openErotic(sT('Эротика: лучшее', 'Erotica: best'), 'vote_average.desc', { 'vote_count.gte': 100 }); } },
                { title: sT('Эротика: новое', 'Erotica: new'), run: function () { openErotic(sT('Эротика: новое', 'Erotica: new'), 'primary_release_date.desc', { 'primary_release_date.lte': today, 'vote_count.gte': 3 }); } }
            ],
            onSelect: function (a) {
                if (a && a.run) a.run();
            },
            onBack: function () {
                Lampa.Controller.toggle('menu');
            }
        });
    }

    var adultMenuItem = null;

    function syncAdultMenu() {
        if (!adultMenuItem) return;
        adultMenuItem.toggleClass('hide', !santorrAdult());
    }

    function addAdultMenu() {
        if (adultMenuItem || typeof $ !== 'function') return;
        var list = $('.menu .menu__list').eq(0);
        if (!list.length) return;
        adultMenuItem = $('<li class="menu__item selector" data-action="santorr_adult">' +
            '<div class="menu__ico"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="none" stroke="currentColor" stroke-width="2"/>' +
            '<text x="12" y="16" text-anchor="middle" font-size="9" font-weight="700" fill="currentColor" font-family="sans-serif">18+</text></svg></div>' +
            '<div class="menu__text">18+</div></li>');
        adultMenuItem.on('hover:enter', showAdultMenu);
        list.append(adultMenuItem);
        syncAdultMenu();
    }

    function bootSantorrTorr() {
        addAdultMenu();
        guardAdultHistory();
        patchTorrserver();
        watchTorrentBadges();
        watchTorrentProgress();
        bootSantorrBot();
        if (Lampa.Listener && !Lampa.Listener.__santorrWarm) {
            Lampa.Listener.__santorrWarm = true;
            Lampa.Listener.follow('full', function (e) {
                if (!e || e.type !== 'complite') return;
                var movie = e.data && e.data.movie;
                if (movie && isTv(movie)) {
                    refreshTvSeasons(movie, function () {
                        warmOnCardOpen(movie);
                    });
                    return;
                }
                warmOnCardOpen(movie);
            });
        }
    }

    function pluginLabel() {
        return tmdb.name + ' ' + tmdb.version;
    }

    function pluginBaseUrl() {
        return String(SANTORR.tsUrl || '').replace(/\/$/, '') + '/tmdb.js';
    }

    function isSantorrPluginUrl(url) {
        return /\/tmdb\.js(\?|$)/.test(String(url || ''));
    }

    function reloadSantorrPluginNow() {
        var next = pluginBaseUrl() + '?v=' + Date.now();
        var keys = [];
        function retarget(list) {
            if (!Array.isArray(list)) return;
            list.forEach(function (p) {
                if (!p || typeof p === 'string') return;
                if (!isSantorrPluginUrl(p.url)) return;
                keys.push(p.url);
                p.url = next;
                p.name = pluginLabel();
                p.author = 'santorr';
                p.descr = sT('Поиск JacRed, прокси TMDB, TorrServer', 'JacRed search, TMDB proxy, TorrServer');
            });
        }
        try {
            if (Lampa.Plugins && typeof Lampa.Plugins.get === 'function') {
                retarget(Lampa.Plugins.get());
                if (typeof Lampa.Plugins.save === 'function') Lampa.Plugins.save();
            } else {
                var list = Lampa.Storage.get('plugins', []);
                if (typeof list === 'string') list = JSON.parse(list);
                retarget(list);
                Lampa.Storage.set('plugins', list);
            }
        } catch (e) {}
        function boot() {
            if (Lampa.Noty) Lampa.Noty.show(sT('santorr — перезагрузка', 'santorr — reloading'));
            setTimeout(function () {
                window.location.reload();
            }, 400);
        }
        if (Lampa.Cache && Lampa.Cache.deleteData && keys.length) {
            var left = keys.length;
            keys.forEach(function (k) {
                Promise.resolve(Lampa.Cache.deleteData('plugins', k)).then(function () {
                    left -= 1;
                    if (!left) boot();
                }, function () {
                    left -= 1;
                    if (!left) boot();
                });
            });
        } else {
            boot();
        }
    }

    function checkSantorrUpdate(silent) {
        try {
            var xhr = new XMLHttpRequest();
            xhr.open('GET', pluginBaseUrl() + '?check=' + Date.now(), true);
            xhr.timeout = 4000;
            xhr.onreadystatechange = function () {
                if (xhr.readyState !== 4 || xhr.status !== 200) return;
                var m = String(xhr.responseText || '').match(/version:\s*'([0-9.]+)'/);
                if (!m || !m[1] || m[1] === tmdb.version) return;
                if (silent) return;
                var key = 'santorr_update_hint_' + m[1];
                if (Lampa.Storage && Lampa.Storage.get(key, false)) return;
                if (Lampa.Storage) Lampa.Storage.set(key, true);
                if (Lampa.Noty) {
                    Lampa.Noty.show(
                        sT('На сервере santorr ', 'The server has santorr ') + m[1] + sT(', у вас ', ', you have ') + tmdb.version +
                        sT('. Обновление только вручную — кнопка ниже.', '. Updates are manual only — use the button below.'),
                        { time: 10000 }
                    );
                }
            };
            xhr.send();
        } catch (e) {}
    }

    function reloadSantorrPlugin() {
        if (!Lampa.Select || !Lampa.Lang) {
            reloadSantorrPluginNow();
            return;
        }
        var enabled = Lampa.Controller && Lampa.Controller.enabled ? Lampa.Controller.enabled() : null;
        Lampa.Select.show({
            title: sT('Обновить плагин santorr?', 'Update the santorr plugin?'),
            items: [
                { title: sT('Обновить и перезагрузить Lampa', 'Update and reload Lampa'), confirm: true },
                { title: sT('Отмена', 'Cancel') }
            ],
            onBack: function () {
                if (enabled && Lampa.Controller) Lampa.Controller.toggle(enabled.name);
            },
            onSelect: function (a) {
                if (enabled && Lampa.Controller) Lampa.Controller.toggle(enabled.name);
                if (a && a.confirm) reloadSantorrPluginNow();
            }
        });
    }

    function applyPluginMeta(list) {
        var label = pluginLabel();
        var descr = sT('Поиск JacRed, прокси TMDB, TorrServer', 'JacRed search, TMDB proxy, TorrServer');
        var changed = false;
        if (!Array.isArray(list)) return false;
        list.forEach(function (p) {
            if (!p || typeof p === 'string') return;
            if (!isSantorrPluginUrl(p.url)) return;
            if (p.name !== label) {
                p.name = label;
                changed = true;
            }
            if (p.author !== 'santorr') {
                p.author = 'santorr';
                changed = true;
            }
            if (p.descr !== descr) {
                p.descr = descr;
                changed = true;
            }
        });
        return changed;
    }

    function savePluginMeta() {
        try {
            if (Lampa.Plugins && typeof Lampa.Plugins.get === 'function') {
                var mem = Lampa.Plugins.get();
                if (applyPluginMeta(mem)) {
                    if (typeof Lampa.Plugins.save === 'function') Lampa.Plugins.save();
                    else Lampa.Storage.set('plugins', mem);
                }
                return;
            }
            var list = Lampa.Storage.get('plugins', []);
            if (typeof list === 'string') list = JSON.parse(list);
            if (applyPluginMeta(list)) Lampa.Storage.set('plugins', list);
        } catch (e) {}
    }

    function showPluginVersion() {
        var label = pluginLabel();
        if (Lampa.SettingsApi && !Lampa.SettingsApi.__santorr) {
            Lampa.SettingsApi.__santorr = true;
            Lampa.SettingsApi.addComponent({
                component: 'santorr',
                name: label,
                icon: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2zm-1 5h2v6l5 3-.8 1.4L11 14z"/></svg>'
            });
            Lampa.SettingsApi.addParam({
                component: 'santorr',
                param: {
                    name: 'santorr_version',
                    type: 'title'
                },
                field: {
                    name: label,
                    description: sT('Поиск JacRed, прокси TMDB, TorrServer. Версия ', 'JacRed search, TMDB proxy, TorrServer. Version ') + tmdb.version
                },
                onRender: function () {
                    checkSantorrUpdate(false);
                }
            });
            Lampa.SettingsApi.addParam({
                component: 'santorr',
                param: {
                    name: 'santorr_reload',
                    type: 'button'
                },
                field: {
                    name: sT('Обновить плагин', 'Update the plugin'),
                    description: sT('Скачать с сервера и перезагрузить Lampa. Только вручную, просмотр прервётся', 'Download from the server and reload Lampa. Manual only; playback will stop')
                },
                onChange: reloadSantorrPlugin
            });
            Lampa.SettingsApi.addParam({
                component: 'santorr',
                param: {
                    name: 'santorr_adult',
                    type: 'trigger',
                    default: false
                },
                field: {
                    name: sT('Контент 18+', '18+ content'),
                    description: sT('Показывать фильмы и раздачи для взрослых первыми, с меткой 18+. Только на этом устройстве', 'Show adult films and torrents first, with an 18+ badge. On this device only')
                },
                onChange: function (v) {
                    if (v === true || v === 'true') Lampa.Storage.set('adult_content_view', true);
                    syncAdultMenu();
                }
            });
        }
        savePluginMeta();
    }

    showPluginVersion();

    var TRACKER_SHORT = [
        { test: /rutracker\.ru/i, label: 'RT.ru', cls: 'rtru' },
        { test: /t-ru\.org|rutracker/i, label: 'RT', cls: 'rt' },
        { test: /noname|nnm/i, label: 'NNM', cls: 'nnm' },
        { test: /kinozal/i, label: 'KZ', cls: 'kz' },
        { test: /rutor/i, label: 'RuTor', cls: 'rutor' },
        { test: /lostfilm/i, label: 'LF', cls: 'lf' },
        { test: /bitru/i, label: 'bitru', cls: 'bitru' },
        { test: /megapeer/i, label: 'Mega', cls: 'mega' },
        { test: /torrentby|torrent\.by/i, label: 'T.by', cls: 'tby' }
    ];

    function shortTracker(name) {
        var n = String(name || '').trim();
        if (!n) return null;
        for (var i = 0; i < TRACKER_SHORT.length; i++) {
            if (TRACKER_SHORT[i].test.test(n)) return TRACKER_SHORT[i];
        }
        return { label: n, cls: 'other' };
    }

    function injectTrackerCss() {
        if (document.getElementById('santorr-tracker-css')) return;
        var css = document.createElement('style');
        css.id = 'santorr-tracker-css';
        css.textContent =
            '.torrent-item__tracker.santorr-trackers{display:none}' +
            '.santorr-tr-row{display:flex;flex-wrap:wrap;gap:.3em;margin:.35em 0 .1em}' +
            '.santorr-tr{display:inline-block;padding:.12em .45em;border-radius:.25em;font-size:.8em;font-weight:700;color:#fff;line-height:1.3}' +
            '.santorr-tr--rutor{background:#2a6a6a}' +
            '.santorr-tr--rt{background:#8a5a2b}' +
            '.santorr-tr--rtru{background:#5c3d28}' +
            '.santorr-tr--kz{background:#2c5282}' +
            '.santorr-tr--nnm{background:#4a3a6b}' +
            '.santorr-tr--lf{background:#8a3030}' +
            '.santorr-tr--bitru{background:#3a5a4a}' +
            '.santorr-tr--mega{background:#5a4a2a}' +
            '.santorr-tr--tby{background:#2a4a5a}' +
            '.santorr-tr--other{background:rgba(255,255,255,.2)}' +
            '.santorr-tr--adult{background:#c0262d;font-weight:700}' +
            '.torrent-item__ffprobe>div.santorr-warn,.torrent-item__ffprobe>.m-resolution.santorr-warn{background:#8a3030!important;background-color:#8a3030!important;box-shadow:inset 0 0 0 .1em rgba(255,170,170,.55)!important;color:#fff!important}' +
            '.santorr-voice{clear:both;display:block;font-style:italic;font-size:.9em;font-weight:400;line-height:1.35;margin:.2em 0 .05em;color:rgba(255,255,255,.62);letter-spacing:.01em}' +
            '.torrent-item__seeds span.santorr-seeds-dead{color:#e07070}' +
            '.torrent-item__seeds span.santorr-seeds-ok{color:#e0c070}' +
            '.torrent-item__seeds span.santorr-seeds-good{color:#70c090}' +
            '#santorr-list-busy{position:absolute;inset:0;z-index:20;display:flex;flex-direction:column;align-items:center;justify-content:center;background:rgba(0,0,0,.78);color:rgba(255,255,255,.82)}' +
            '.santorr-list-busy__spin{width:2.4em;height:2.4em;border:3px solid rgba(255,255,255,.18);border-top-color:rgba(255,255,255,.9);border-radius:50%;animation:santorr-spin .85s linear infinite;margin-bottom:.8em}' +
            '.santorr-list-busy__text{font-size:1.05em;line-height:1.4;text-align:center;padding:0 1em}' +
            '@keyframes santorr-spin{to{transform:rotate(360deg)}}' +
            '.torrent-serial.santorr-continue-focus,.torrent-file.santorr-continue-focus{box-shadow:inset 0 0 0 .14em rgba(112,192,144,.95)!important}';
        document.head.appendChild(css);
    }

    var watchFocus = null;

    function watchFileId(card) {
        if (!card || !Lampa.Utils || !Lampa.Utils.hash) return '';
        return Lampa.Utils.hash(card.number_of_seasons ? card.original_name : card.original_title);
    }

    function santorrWatchKey(card) {
        if (!card || !card.id) return '';
        return 'santorr_watch_' + card.id;
    }

    function readSantorrWatch(card) {
        if (!card || !Lampa.Storage) return null;
        var raw = Lampa.Storage.get(santorrWatchKey(card), '{}');
        if (typeof raw === 'string') {
            try { raw = JSON.parse(raw); } catch (e) { raw = {}; }
        }
        if (!raw || !raw.season || !raw.episode) return null;
        return {
            season: raw.season,
            episode: raw.episode,
            view: timelineView(card, raw.season, raw.episode),
            source: 'torrent'
        };
    }

    function writeSantorrWatch(card, season, episode) {
        if (!card || !Lampa.Storage || !season || !episode) return;
        Lampa.Storage.set(santorrWatchKey(card), {
            season: season,
            episode: episode,
            at: Date.now()
        });
        writeOnlineWatchedLast(card, { season: season, episode: episode, view: timelineView(card, season, episode) }, true);
        reportNowPlaying(card, season, episode, '', timelineView(card, season, episode));
    }

    var lastWatchSync = { key: '', season: 0, episode: 0 };

    function syncWatchToBot() {
        if (!botBaseUrl() || !SANTORR.botToken) return;
        try {
            var act = Lampa.Activity && Lampa.Activity.active && Lampa.Activity.active();
            var movie = act && (act.movie || act.card);
            if (!movie || !isTv(movie)) return;
            var pos = readContinuePositionSync(movie);
            if (!pos || !pos.season || !pos.episode) return;
            // a guess based on the season filter is not sent to the bot: it is not a viewing
            if (pos.guess) return;
            var key = String(movie.id || movie.tmdb_id || '');
            if (key === lastWatchSync.key && pos.season === lastWatchSync.season && pos.episode === lastWatchSync.episode) return;
            lastWatchSync = { key: key, season: pos.season, episode: pos.episode };
            var view = pos.view || timelineView(movie, pos.season, pos.episode);
            reportNowPlaying(movie, pos.season, pos.episode, '', view);
        } catch (e) {}
    }

    function readFilterSeason(card) {
        if (!card || !Lampa.Storage) return 0;
        var cid = filterCardId(card);
        if (!cid) return 0;
        var all = Lampa.Storage.cache('torrents_filter_data', 500, {});
        var need = all[cid];
        if (!need) {
            need = Lampa.Storage.get('torrents_filter', '{}');
            if (typeof need === 'string') {
                try { need = JSON.parse(need); } catch (e) { need = {}; }
            }
        }
        var seasons = need && need.season;
        if (!seasons || !seasons.length) return 0;
        var max = 0;
        seasons.forEach(function (s) {
            var n = parseInt(s, 10);
            if (n > max) max = n;
        });
        return max;
    }

    function episodeHashes(card, season, episode) {
        var titles = [];
        if (card.original_title) titles.push(card.original_title);
        if (card.original_name && titles.indexOf(card.original_name) < 0) titles.push(card.original_name);
        if (!titles.length && (card.title || card.name)) titles.push(card.title || card.name);
        var out = [];
        titles.forEach(function (title) {
            out.push(Lampa.Utils.hash([season, season > 10 ? ':' : '', episode, title].join('')));
        });
        return out;
    }

    function timelineView(card, season, episode) {
        var best = { percent: 0, time: 0, duration: 0 };
        if (!Lampa.Timeline || !Lampa.Timeline.view) return best;
        episodeHashes(card, season, episode).forEach(function (hash) {
            var view = Lampa.Timeline.view(hash);
            if (view && view.percent > best.percent) best = view;
        });
        return best;
    }

    function episodeRank(season, episode) {
        return (parseInt(season, 10) || 0) * 1000 + (parseInt(episode, 10) || 0);
    }

    function mergeContinuePositions(saved, next) {
        if (!next || !next.season || !next.episode) return saved;
        if (!saved || !saved.season || !saved.episode) return next;
        if (saved.source === 'torrent' &&
            episodeRank(next.season, next.episode) < episodeRank(saved.season, saved.episode)) {
            return saved;
        }
        return episodeRank(next.season, next.episode) >= episodeRank(saved.season, saved.episode) ? next : saved;
    }

    function readContinuePositionSync(card) {
        if (!card || !isTv(card)) return readOnlineWatchedLast(card);
        var torrent = readSantorrWatch(card);
        if (torrent) return torrent;
        var saved = readOnlineWatchedLast(card);
        var floor = readFilterSeason(card);
        // Without a saved entry for the card, the season filter is the shared one, left over from the previous
        // series: that is how "Ayda!", which has one season, got S02E01.
        var total = parseInt(card.number_of_seasons, 10) || 0;
        if (total && floor > total) floor = 0;
        if (saved && total && (parseInt(saved.season, 10) || 0) > total) saved = null;
        if (saved && floor && (parseInt(saved.season, 10) || 0) < floor) saved = null;
        if (saved) return saved;
        if (floor) return { season: floor, episode: 1, view: { percent: 0 }, guess: true };
        return null;
    }

    function readOnlineWatchedLast(card) {
        if (!Lampa.Storage) return null;
        var watched = Lampa.Storage.cache('online_watched_last', 5000, {});
        var filed = watched[watchFileId(card)];
        if (!filed || !filed.season || !filed.episode) return null;
        return {
            season: filed.season,
            episode: filed.episode,
            view: timelineView(card, filed.season, filed.episode)
        };
    }

    function paintWatchedHistoryDom(pos) {
        if (!pos) return false;
        var body = document.querySelector('.watched-history__body');
        if (!body) return false;
        var parts = ['Torrent'];
        if (Lampa.Lang) {
            parts.push(Lampa.Lang.translate('torrent_serial_season') + ' ' + pos.season);
            parts.push(Lampa.Lang.translate('torrent_serial_episode') + ' ' + pos.episode);
        } else {
            parts.push(sT('Сезон ', 'Season ') + pos.season);
            parts.push(sT('Серия ', 'Episode ') + pos.episode);
        }
        body.textContent = '';
        parts.forEach(function (text) {
            var span = document.createElement('span');
            span.textContent = text;
            body.appendChild(span);
        });
        return true;
    }

    function schedulePaintHistory(pos) {
        if (!pos) return;
        var tries = 0;
        var timer = setInterval(function () {
            if (paintWatchedHistoryDom(pos) || tries++ > 20) clearInterval(timer);
        }, 200);
    }

    function filterCardId(card) {
        if (!card || !card.id) return '';
        return card.id + ':' + (card.number_of_seasons ? 'tv' : 'movie');
    }

    function applySeasonFilter(card, season) {
        if (!card || !season || !Lampa.Storage) return;
        var cid = filterCardId(card);
        if (!cid) return;
        var all = Lampa.Storage.cache('torrents_filter_data', 500, {});
        var need = all[cid];
        if (!need) {
            need = Lampa.Storage.get('torrents_filter', '{}');
            if (typeof need === 'string') {
                try { need = JSON.parse(need); } catch (e) { need = {}; }
            }
        }
        if (!need || typeof need !== 'object') need = {};
        need.season = [String(season)];
        all[cid] = need;
        Lampa.Storage.set('torrents_filter_data', all);
        Lampa.Storage.set('torrents_filter', need);
    }

    function writeOnlineWatchedLast(card, pos, force) {
        if (!Lampa.Storage || !pos || !pos.season || !pos.episode) return;
        if (!force) {
            pos = mergeContinuePositions(readOnlineWatchedLast(card), pos);
            if (!pos) return;
        }
        var watched = Lampa.Storage.cache('online_watched_last', 5000, {});
        var id = watchFileId(card);
        var prev = watched[id] || {};
        watched[id] = {
            balanser_name: 'Torrent',
            season: pos.season,
            episode: pos.episode,
            voice_name: prev.voice_name || ''
        };
        Lampa.Storage.set('online_watched_last', watched);
        schedulePaintHistory(pos);
        applySeasonFilter(card, pos.season);
    }

    function syncWatchHistory(card) {
        if (!card || !isTv(card)) return;
        var pos = readContinuePositionSync(card);
        if (!pos || pos.guess) return;
        writeOnlineWatchedLast(card, pos, true);
    }

    function matchTorrentEpisode(element, pos) {
        if (!element || !pos) return false;
        return parseInt(element.season, 10) === parseInt(pos.season, 10) &&
            parseInt(element.episode, 10) === parseInt(pos.episode, 10);
    }

    function modalScroll() {
        if (!Lampa.Modal || !Lampa.Modal.scroll) return null;
        try {
            return Lampa.Modal.scroll();
        } catch (e) {
            return null;
        }
    }

    function pickContinueItem(rendered, pos) {
        if (!rendered || !pos) return null;
        var i;
        for (i = 0; i < rendered.length; i++) {
            if (matchTorrentEpisode(rendered[i].element, pos)) return rendered[i].item;
        }
        return null;
    }

    function focusTorrentFileRow(item) {
        if (!item || !item[0]) return false;
        var node = item[0];
        node.style.visibility = 'visible';
        node.classList.add('santorr-continue-focus');
        var scroll = modalScroll();
        if (!scroll || !scroll.render) return false;
        try {
            if (Lampa.Controller && Lampa.Controller.collectionFocus) {
                Lampa.Controller.collectionFocus(item, scroll.render());
            }
            if (scroll.immediate) scroll.immediate(item, true);
            else if (scroll.update) scroll.update(item, true);
            return true;
        } catch (e) {
            return false;
        }
    }

    function focusContinueFile() {
        if (!watchFocus || !watchFocus.pos || watchFocus.focused) return;
        var item = pickContinueItem(watchFocus.rendered, watchFocus.pos);
        if (!item) return;
        if (focusTorrentFileRow(item)) watchFocus.focused = true;
    }

    function scheduleFocusRetries() {
        if (!watchFocus || watchFocus.focused) return;
        [0, 80, 200, 450, 900, 1600, 2800, 4500].forEach(function (ms) {
            setTimeout(focusContinueFile, ms);
        });
    }

    function watchTorrentProgress() {
        if (!Lampa.Listener || Lampa.Listener.__santorrWatch) return;
        Lampa.Listener.__santorrWatch = true;
        Lampa.Listener.follow('torrent_file', function (e) {
            if (!e) return;
            if (e.type === 'onenter' && e.element && e.params && e.params.movie) {
                if (e.element.season && e.element.episode) {
                    writeSantorrWatch(e.params.movie, e.element.season, e.element.episode);
                }
                reportNowPlaying(
                    e.params.movie,
                    e.element.season,
                    e.element.episode,
                    e.element.title || e.element.path || '',
                    null
                );
                return;
            }
            if (e.type === 'list_open') {
                watchFocus = {
                    movie: e.params && e.params.movie,
                    pos: null,
                    rendered: [],
                    focused: false,
                    total: (e.items && e.items.length) || 0
                };
                if (watchFocus.movie && isTv(watchFocus.movie)) {
                    refreshTvSeasons(watchFocus.movie, function () {
                        watchFocus.pos = readContinuePositionSync(watchFocus.movie);
                        if (watchFocus.pos) {
                            reportNowPlaying(
                                watchFocus.movie,
                                watchFocus.pos.season,
                                watchFocus.pos.episode,
                                '',
                                watchFocus.pos.view || null
                            );
                        }
                        scheduleFocusRetries();
                    });
                }
                return;
            }
            if (e.type === 'list_close') {
                watchFocus = null;
                return;
            }
            if (e.type !== 'render' || !watchFocus || !e.element) return;
            watchFocus.rendered.push({ element: e.element, item: e.item });
            if (!watchFocus.pos || watchFocus.focused) return;
            if (!watchFocus.total || watchFocus.rendered.length >= watchFocus.total) {
                setTimeout(focusContinueFile, 0);
            }
        });
    }

    var VOICE_STUDIO = [
        { test: /lostfilm/i, label: 'LostFilm' },
        { test: /hdrezka/i, label: 'HDRezka' },
        { test: /tvshows/i, label: 'TVShows' },
        { test: /newstudio/i, label: 'NewStudio' },
        { test: /coldfilm/i, label: 'ColdFilm' },
        { test: /baibako/i, label: 'BaibaKo' },
        { test: /kubik/i, label: 'Kubik' },
        { test: /kerob/i, label: 'Kerob' },
        { test: /невафильм|nevafilm/i, label: 'Невафильм' },
        { test: /пифагор|pythagor/i, label: 'Пифагор' },
        { test: /red\s*head/i, label: 'RHS' }
    ];

    function voiceLineFromTitle(t) {
        var types = [];
        if (/\bmvo\b|многоголос/i.test(t)) types.push('MVO');
        if (/(^|[^a-zа-яё])(dub|дубляж|дублирован)([^a-zа-яё]|$)/i.test(t)) types.push('Dub');
        if (/\bdvo\b|дву[хг]олос/i.test(t)) types.push('DVO');
        if (/\bavo\b|авторск(ий|ая)\s*(перевод|озвуч)/i.test(t)) types.push('AVO');
        if (!types.length && /(^|[^a-zа-яё])(vo|одноголос)([^a-zа-яё]|$)/i.test(t)) types.push('VO');
        if (types.length > 2) types = types.slice(0, 2);
        var studio = '';
        for (var i = 0; i < VOICE_STUDIO.length; i++) {
            if (VOICE_STUDIO[i].test.test(t)) {
                studio = VOICE_STUDIO[i].label;
                break;
            }
        }
        if (!studio) {
            var m = t.match(/\b(?:mvo|dvo|avo|dub|vo)\s*\(([^)]{2,48})\)/i);
            if (m) studio = m[1].replace(/\s{2,}/g, ' ').trim();
        }
        var parts = [];
        if (types.length) parts.push(types.join(' + '));
        else if (/(^|[^a-zа-яё])(rus?|рус(ская|ский)?)([^a-zа-яё]|$)/i.test(t)) parts.push(sT('рус.', 'RU'));
        if (studio) parts.push(studio);
        return parts.join(' · ');
    }

    function extraFromTitle(title) {
        var t = String(title || '');
        var out = [];
        if (/\b(camrip|hdcam|telesync|screener)\b/i.test(t) || /(^|[^a-zа-я])(ts|cam|tc)([^a-zа-я]|$)/i.test(t)) {
            out.push({ label: 'TS', cls: 'warn' });
        }
        if (/\b(2160p|uhd|4k)\b/i.test(t)) out.push({ label: '4K', cls: 'res' });
        else if (/\b1080p\b/i.test(t)) out.push({ label: 'FHD', cls: 'res' });
        else if (/\b720p\b/i.test(t)) out.push({ label: 'HD', cls: 'res' });
        if (/\bdolby\s*vision|\bdv\b/i.test(t)) out.push({ label: 'DV', cls: 'hdr' });
        else if (/\bhdr10\+|\bhdr\b/i.test(t)) out.push({ label: 'HDR', cls: 'hdr' });
        if (/\bav1\b/i.test(t)) out.push({ label: 'AV1', cls: 'codec' });
        else if (/\bhevc|x265|h\.?265\b/i.test(t)) out.push({ label: 'HEVC', cls: 'codec' });
        else if (/\bavc|x264|h\.?264\b/i.test(t)) out.push({ label: 'AVC', cls: 'codec' });
        if (/\bremux|bdremux|blu-?ray|bluray|bdrip\b/i.test(t)) out.push({ label: 'BD', cls: 'src' });
        else if (/\bweb-?dl\b/i.test(t)) out.push({ label: 'WEB-DL', cls: 'src' });
        else if (/\bwebrip\b/i.test(t)) out.push({ label: 'WEBRip', cls: 'src' });
        else if (/\bhdrip\b/i.test(t)) out.push({ label: 'HDRip', cls: 'src' });
        if (/\batmos\b/i.test(t)) out.push({ label: 'Atmos', cls: 'audio' });
        else if (/\btruehd\b/i.test(t)) out.push({ label: 'TrueHD', cls: 'audio' });
        else if (/\bdts-?hd|\bdts\b/i.test(t)) out.push({ label: 'DTS', cls: 'audio' });
        return out;
    }

    function addFfprobeTag(probe, label, warn) {
        var div = document.createElement('div');
        div.className = warn ? 'm-resolution santorr-warn' : 'm-resolution';
        div.textContent = label;
        probe.appendChild(div);
    }

    function markWarnTags(probe) {
        var kids = probe.children;
        for (var i = 0; i < kids.length; i++) {
            var txt = (kids[i].textContent || '').trim().toUpperCase();
            if (txt === 'TS' || txt === 'CAM' || txt === 'TC' || txt === 'CAMRIP' || txt === 'SCREENER' || txt === 'TELESYNC') {
                kids[i].classList.add('santorr-warn');
            }
        }
    }

    function colorSeeds(node, seeds) {
        var span = node.querySelector('.torrent-item__seeds span');
        if (!span) return;
        var n = parseInt(seeds, 10) || 0;
        span.classList.remove('santorr-seeds-dead', 'santorr-seeds-ok', 'santorr-seeds-good');
        if (n < 3) span.classList.add('santorr-seeds-dead');
        else if (n < 10) span.classList.add('santorr-seeds-ok');
        else span.classList.add('santorr-seeds-good');
    }

    function ffprobeBox(node) {
        var probe = node.querySelector('.torrent-item__ffprobe');
        if (probe) {
            probe.classList.remove('hide');
            return probe;
        }
        probe = document.createElement('div');
        probe.className = 'torrent-item__ffprobe';
        var details = node.querySelector('.torrent-item__details');
        if (details && details.parentNode) details.parentNode.insertBefore(probe, details.nextSibling);
        else node.appendChild(probe);
        return probe;
    }

    function hideNativeVoiceChips(probe) {
        if (!probe) return;
        var kids = probe.children;
        for (var i = kids.length - 1; i >= 0; i--) {
            var txt = (kids[i].textContent || '').trim();
            if (/^(MVO|Dub|DVO|AVO|VO|RU|Дубляж|Многоголосый|Двухголосый|Двуголосый|Одноголосый|Авторский|LostFilm|HDRezka|TVShows)(\+.*)?$/i.test(txt)) {
                kids[i].style.display = 'none';
            }
        }
    }

    function paintVoice(node, element) {
        var line = '';
        var voices = element && element.info && element.info.voices;
        if (voices && voices.length) {
            var known = [];
            voices.forEach(function (v) {
                for (var i = 0; i < VOICE_STUDIO.length; i++) {
                    if (VOICE_STUDIO[i].test.test(String(v)) && known.indexOf(VOICE_STUDIO[i].label) < 0) {
                        known.push(VOICE_STUDIO[i].label);
                    }
                }
            });
            if (known.length) line = known.slice(0, 3).join(' · ');
        }
        if (!line) line = voiceLineFromTitle(element && element.Title || '');
        var el = node.querySelector('.santorr-voice');
        if (!line) {
            if (el && el.parentNode) el.parentNode.removeChild(el);
            return;
        }
        if (!el) {
            el = document.createElement('div');
            el.className = 'santorr-voice';
            var probe = node.querySelector('.torrent-item__ffprobe');
            var details = node.querySelector('.torrent-item__details');
            if (probe && probe.parentNode) probe.parentNode.insertBefore(el, probe.nextSibling);
            else if (details && details.parentNode) details.parentNode.insertBefore(el, details.nextSibling);
            else node.appendChild(el);
        }
        el.textContent = line;
        hideNativeVoiceChips(node.querySelector('.torrent-item__ffprobe'));
    }

    function paintQuality(node, element) {
        var extras = extraFromTitle(element && element.Title);
        var probe = node.querySelector('.torrent-item__ffprobe');
        if (probe || extras.length) {
            if (!probe) probe = ffprobeBox(node);
            probe.classList.remove('hide');
            var already = [];
            for (var i = 0; i < probe.children.length; i++) {
                already.push((probe.children[i].textContent || '').trim().toUpperCase());
            }
            extras.forEach(function (s) {
                var lab = s.label.toUpperCase();
                if (already.indexOf(lab) >= 0) return;
                addFfprobeTag(probe, s.label, s.cls === 'warn');
                already.push(lab);
            });
            markWarnTags(probe);
        }
        paintVoice(node, element);
    }

    function trackerBits(element) {
        return String((element && element.Tracker) || '')
            .split(',')
            .map(function (p) { return p.trim(); })
            .filter(Boolean);
    }

    function ensureTrRow(node) {
        var row = node.querySelector('.santorr-tr-row');
        if (row) return row;
        row = document.createElement('div');
        row.className = 'santorr-tr-row';
        var title = node.querySelector('.torrent-item__title');
        if (title && title.parentNode) title.parentNode.insertBefore(row, title.nextSibling);
        else node.insertBefore(row, node.firstChild);
        return row;
    }

    function paintLivePeers(hash) {
        var node = peerNodes[hash];
        var hit = peerCache[hash];
        if (!node || !hit || !document.body.contains(node)) return;
        if (!hit.peers) return;
        var span = node.querySelector('.torrent-item__seeds span');
        if (!span) return;
        span.textContent = String(hit.peers);
        colorSeeds(node, hit.peers);
        if (node.getAttribute('data-santorr-peers') !== String(hit.peers)) {
            node.setAttribute('data-santorr-peers', String(hit.peers));
            scheduleResort();
        }
    }

    function torrentListRoot() {
        var items = document.querySelectorAll('[data-santorr-peers]');
        if (items.length) return items[items.length - 1].parentNode;
        var alt = document.querySelector('.torrent-item__title');
        return alt && alt.parentNode && alt.parentNode.parentNode ? alt.parentNode.parentNode : null;
    }

    function listTorrentRows(parent) {
        if (!parent || !parent.children) return [];
        var out = [];
        for (var i = 0; i < parent.children.length; i++) {
            var ch = parent.children[i];
            if (ch.querySelector && ch.querySelector('.torrent-item__title')) out.push(ch);
        }
        return out;
    }

    function hideListBusy() {
        clearTimeout(listBusyHideTimer);
        listBusyHideTimer = null;
        if (listBusyOverlay && listBusyOverlay.parentNode) {
            listBusyOverlay.parentNode.removeChild(listBusyOverlay);
        }
        listBusyOverlay = null;
    }

    function showListBusy() {
        hideListBusy();
        var root = torrentListRoot();
        if (!root) return;
        if (window.getComputedStyle(root).position === 'static') root.style.position = 'relative';
        var box = document.createElement('div');
        box.id = 'santorr-list-busy';
        box.innerHTML = '<div class="santorr-list-busy__spin"></div>' +
            '<div class="santorr-list-busy__text">' + sT('Сверяем живых пиров…', 'Checking live peers…') + '</div>';
        root.appendChild(box);
        listBusyOverlay = box;
        scheduleResort();
        listBusyHideTimer = setTimeout(function () {
            scheduleResortWhenReady(true);
            hideListBusy();
        }, LIST_BUSY_MS);
    }

    function armListBusy() {
        pendingListBusy = true;
        listBusyShown = false;
        listResortAttempts = 0;
        resortLockedFor = null;
        hideListBusy();
    }

    function maybeStartListBusy() {
        if (!pendingListBusy || listBusyShown) return;
        listBusyShown = true;
        pendingListBusy = false;
        setTimeout(showListBusy, 60);
    }

    function scheduleResort() {
        scheduleResortWhenReady(false);
    }

    function scheduleResortWhenReady(force) {
        var sort = Lampa.Storage && Lampa.Storage.field('torrents_sort');
        if (sort && sort !== 'Seeders') return;
        clearTimeout(listResortReadyTimer);
        var wait = force ? 80 : 400;
        listResortReadyTimer = setTimeout(function () {
            listResortReadyTimer = null;
            var parent = torrentListRoot();
            if (!parent) return;
            var rows = listTorrentRows(parent);
            var marked = parent.querySelectorAll('[data-santorr-peers]');
            if (!force && marked.length < rows.length && listResortAttempts < 10) {
                listResortAttempts++;
                scheduleResortWhenReady(false);
                return;
            }
            listResortAttempts = 0;
            resortByLivePeers();
        }, wait);
    }

    function resortByLivePeers() {
        resortTimer = null;
        var parent = torrentListRoot();
        if (!parent || resortLockedFor === parent) return;
        var items = listTorrentRows(parent);
        if (items.length < 2) return;
        var sorted = items.slice().sort(function (a, b) {
            var adA = a.hasAttribute('data-santorr-adult');
            var adB = b.hasAttribute('data-santorr-adult');
            if (adA !== adB) return adA ? -1 : 1;
            return (parseInt(b.getAttribute('data-santorr-peers'), 10) || 0) -
                (parseInt(a.getAttribute('data-santorr-peers'), 10) || 0);
        });
        var changed = sorted.some(function (node, idx) {
            return node !== items[idx];
        });
        if (changed) {
            sorted.forEach(function (node) {
                parent.appendChild(node);
            });
        }
        var topPeers = parseInt(sorted[0].getAttribute('data-santorr-peers'), 10) || 0;
        var topSize = parseInt(sorted[0].getAttribute('data-santorr-size'), 10) || 0;
        if (topPeers >= GOOD_PEERS && topSize && topSize <= AIM_SIZE) resortLockedFor = parent;
    }

    function paintTrackers(item, element) {
        var node = item && item[0] ? item[0] : item;
        if (!node || !node.querySelector) return;
        colorSeeds(node, element && element.Seeders);
        var box = node.querySelector('.torrent-item__tracker');
        var chips = [];
        var seen = {};
        trackerBits(element).forEach(function (part) {
            var s = shortTracker(part);
            if (!s || seen[s.label]) return;
            seen[s.label] = true;
            chips.push(s);
        });
        if (element && element.__santorrAdult) chips.unshift({ label: '18+', cls: 'adult' });
        var hash = magnetHash(element && (element.MagnetUri || element.Link));
        if (hash) peerNodes[hash] = node;
        if (element && element.__santorrAdult) node.setAttribute('data-santorr-adult', '1');
        node.setAttribute('data-santorr-peers', String(releaseScore(element)));
        node.setAttribute('data-santorr-size', String(sizeBytes(element)));
        if (chips.length && box) {
            box.className += (box.className.indexOf('santorr-trackers') < 0 ? ' santorr-trackers' : '');
            box.setAttribute('data-santorr', '1');
            var row = ensureTrRow(node);
            row.textContent = '';
            chips.forEach(function (s) {
                var span = document.createElement('span');
                span.className = 'santorr-tr santorr-tr--' + s.cls;
                span.textContent = s.label;
                row.appendChild(span);
            });
        }
        paintQuality(node, element);
        if (hash) paintLivePeers(hash);
        scheduleResortWhenReady(false);
    }

    function watchTorrentBadges() {
        injectTrackerCss();
        if (!Lampa.Listener || Lampa.Listener.__santorrBadges) return;
        Lampa.Listener.__santorrBadges = true;
        Lampa.Listener.follow('torrent', function (e) {
            if (!e || e.type !== 'render' || !e.item) return;
            if (e.element && e.element.__santorrSeasonHint) {
                try {
                    e.item.hide();
                } catch (err) {}
                return;
            }
            maybeStartListBusy();
            paintTrackers(e.item, e.element);
            setTimeout(function () {
                paintTrackers(e.item, e.element);
            }, 40);
        });
    }

    if (window.appready) bootSantorrTorr();
    else if (Lampa.Listener) {
        Lampa.Listener.follow('app', function (e) {
            if (e && e.type === 'ready') bootSantorrTorr();
        });
    }
})();
