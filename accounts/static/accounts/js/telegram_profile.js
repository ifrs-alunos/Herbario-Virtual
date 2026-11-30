// Tela "Dados pessoais": mostra o que fazer para receber os alertas pelo
// Telegram assim que o usuário digita o @, antes mesmo de salvar.
//
// O quadro com data-tg-box="server" descreve o @ que está salvo e vem pronto do
// servidor (telegram_bot.services.profile_telegram_status). Enquanto o campo
// tiver um @ diferente do salvo, ele dá lugar ao "preview".

(function () {
    var box = document.getElementById('telegram-instructions');
    var input = document.getElementById('id_telegram_username');
    if (!box || !input) {
        return;
    }

    // Mesma regra do servidor (accounts.models.profile).
    var USERNAME_RE = /^[A-Za-z0-9_]{5,32}$/;

    // Espelha normalize_telegram_username(): aceita "@Fulano" e o link t.me/Fulano.
    function normalize(value) {
        return (value || '')
            .trim()
            .replace(/^(https?:\/\/)?(t\.me|telegram\.me)\//i, '')
            .replace(/^@+/, '')
            .trim()
            .toLowerCase();
    }

    var saved = box.dataset.saved || '';
    var preview = box.querySelector('[data-tg-box="preview"]');
    var removing = box.querySelector('[data-tg-box="removing"]');
    var server = box.querySelector('[data-tg-box="server"]');
    var typed = box.querySelector('[data-tg-typed]');

    function update() {
        var value = normalize(input.value);
        var changed = value !== saved;

        preview.hidden = !(changed && USERNAME_RE.test(value));
        removing.hidden = !(changed && value === '' && saved !== '');
        if (server) {
            server.hidden = changed;
        }
        typed.textContent = value;
    }

    input.addEventListener('input', update);
    update();
})();
