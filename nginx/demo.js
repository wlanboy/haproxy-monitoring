// Antworten der Demo-Ports aus nginx/nginx.conf

// 200 nach einer zufälligen Verzögerung zwischen 200 und 1500 ms
function slow(r) {
    const ms = 200 + Math.floor(Math.random() * 1300);
    setTimeout(() => r.return(200, `slow ${ms}ms\n`), ms);
}

// 20 % der Anfragen enden mit 500
function flaky(r) {
    if (Math.random() < 0.2) {
        r.return(500, "error\n");
    } else {
        r.return(200, "ok\n");
    }
}

// Wechselt alle zwei Minuten zwischen 200 und 503
function flapping(r) {
    const up = Math.floor(Date.now() / 120000) % 2 === 0;
    r.return(up ? 200 : 503, up ? "up\n" : "down\n");
}

// Antwortet erst nach 120 s. HAProxy-Check (inter 10s), Blackbox (10 s) und
// HAProxy-Timeout (30 s) geben vorher auf.
function hang(r) {
    setTimeout(() => r.return(504, "hang\n"), 120000);
}

export default { slow, flaky, flapping, hang };
