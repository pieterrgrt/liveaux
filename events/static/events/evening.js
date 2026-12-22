// The front page: an evening from 18:00 to 05:00. At six a screen lights the room; slide on and it
// turns blue and the city goes past the window. The light only moves while you slide, and for a
// moment after: then it comes to a stop and nothing is drawn any more.
(function () {
  "use strict";

  var stage = document.querySelector("[data-evening]");
  if (!stage) return;
  var canvas = stage.querySelector("canvas");
  var ctx = canvas.getContext("2d");
  var input = stage.querySelector("input");
  var hours = Array.prototype.slice.call(stage.querySelectorAll(".hours li"));
  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)");

  var SCALE = 0.3;       // drawn small and stretched: that is the blur
  var LENGTH = +input.max;
  var minutes = +input.value;
  var shown = minutes;   // what is on screen; it catches up with the thumb
  var travelled = 0;     // how far the city has gone past, in stage widths
  var speed = 0;
  var last = 0;
  var frame = 0;

  // The same city on every visit: a small seeded generator instead of Math.random.
  var seed = 11;
  function random() { return (seed = (seed * 16807) % 2147483647) / 2147483647; }

  var COLOURS = ["64,104,255", "64,104,255", "96,140,255", "190,225,255", "110,235,210", "255,110,50"];
  var lights = [];
  for (var i = 0; i < 44; i++) {
    var depth = random();
    lights.push({
      x: random() * 2.4,
      // Most of the city passes behind the number; the words below stay on a calm ground.
      y: 0.1 + Math.pow(random(), 1.2) * 0.62,
      length: 0.18 + random() * 0.8,
      height: 1.5 + Math.pow(random(), 3) * 38,
      speed: 0.3 + depth * 1.3,
      alpha: 0.16 + random() * 0.42,
      colour: COLOURS[Math.floor(random() * COLOURS.length)]
    });
  }

  function mix(a, b, t) { return a + (b - a) * t; }
  function rgb(a, b, t) {
    return "rgb(" + a.map(function (v, k) { return Math.round(mix(v, b[k], t)); }).join(",") + ")";
  }

  function streak(x, y, length, height, colour, alpha) {
    var fade = ctx.createLinearGradient(x, 0, x + length, 0);
    fade.addColorStop(0, "rgba(" + colour + ",0)");
    fade.addColorStop(0.3, "rgba(" + colour + "," + alpha * 0.6 + ")");
    fade.addColorStop(0.8, "rgba(" + colour + "," + alpha + ")");
    fade.addColorStop(1, "rgba(" + colour + ",0)");
    ctx.fillStyle = fade;
    // Layers that grow and add up: a soft edge without a filter.
    for (var k = 1; k <= 7; k++) {
      ctx.globalAlpha = 0.17;
      ctx.fillRect(x, y - (height * k) / 5, length, (height * k) / 2.5);
    }
    ctx.globalAlpha = 1;
  }

  // The room at six: a screen, and its light on the wall. It slides out of the picture as you leave.
  function room(w, h, home, out) {
    var x = w * (0.66 - out * 1.1);
    var y = h * 0.4;
    var glow = ctx.createRadialGradient(x, y, 4, x, y, Math.max(w, h) * 0.75);
    glow.addColorStop(0, "rgba(110,235,205," + 0.42 * home + ")");
    glow.addColorStop(0.3, "rgba(30,140,125," + 0.45 * home + ")");
    glow.addColorStop(1, "rgba(0,40,50,0)");
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, w, h);
    var sw = Math.min(w * 0.5, h * 0.62);
    var sh = sw * 0.58;
    for (var k = 5; k >= 0; k--) {
      ctx.fillStyle = "rgba(150,235,210," + 0.065 * home + ")";
      ctx.fillRect(x - sw / 2 - k * 1.5, y - sh / 2 - k * 1.5, sw + k * 3, sh + k * 3);
    }
  }

  function draw() {
    var w = canvas.width;
    var h = canvas.height;
    var t = shown / LENGTH;
    var out = Math.min(1, Math.max(0, (shown - 60) / 120));      // you leave between seven and nine
    var back = Math.min(1, Math.max(0, (shown - 600) / 60));     // and you're home again at five
    var home = Math.max(1 - out, back * 0.7);
    var city = Math.min(1, out * 1.1) * (1 - back * 0.75);

    ctx.globalCompositeOperation = "source-over";
    var ground = ctx.createLinearGradient(0, 0, 0, h);
    ground.addColorStop(0, rgb([4, 40, 44], [16, 26, 128], city));
    ground.addColorStop(0.6, rgb([5, 44, 46], [12, 20, 104], city));
    ground.addColorStop(1, rgb([10, 16, 72], [10, 16, 72], city));
    ctx.fillStyle = ground;
    ctx.fillRect(0, 0, w, h);

    ctx.globalCompositeOperation = "lighter";
    if (home > 0.01) room(w, h, home, back > 0 ? 1 - back : out);
    if (city > 0.01) {
      // Faster means longer and thinner, as on a slow shutter.
      var rush = Math.min(1, Math.abs(speed) * 1.4);
      lights.forEach(function (light) {
        var length = w * light.length * (0.7 + rush * 1.6);
        var span = w * 2.4 + length;
        var x = ((light.x * w - travelled * light.speed * w) % span + span) % span - length;
        streak(x, h * light.y, length, light.height * SCALE * 2 * (1 - rush * 0.35), light.colour, light.alpha * city);
      });
      // A train now and then: a band of lit windows.
      var train = ((travelled * 1.5 + 0.35) % 3) * w * 1.6 - w * 1.2;
      for (var n = 0; n < 7; n++) {
        streak(train + n * w * 0.17, h * 0.56, w * 0.15 * (1 + rush), h * 0.03, "205,250,235", 0.34 * city * (1 - t * 0.4));
      }
    }

    // No light gets brighter than white type can stand on.
    ctx.globalCompositeOperation = "darken";
    ctx.fillStyle = rgb([112, 146, 232], [84, 156, 140], home);
    ctx.fillRect(0, 0, w, h);

    // Ground for the header, and for the words and the slider.
    ctx.globalCompositeOperation = "source-over";
    var top = ctx.createLinearGradient(0, 0, 0, 110 * SCALE);
    top.addColorStop(0, "rgba(10,16,72,0.6)");
    top.addColorStop(0.6, "rgba(10,16,72,0.5)");
    top.addColorStop(1, "rgba(10,16,72,0)");
    ctx.fillStyle = top;
    ctx.fillRect(0, 0, w, h);
    var shade = ctx.createLinearGradient(0, h * 0.5, 0, h);
    shade.addColorStop(0, "rgba(10,16,72,0)");
    shade.addColorStop(0.45, "rgba(10,16,72,0.75)");
    shade.addColorStop(1, "rgba(10,16,72,1)");
    ctx.fillStyle = shade;
    ctx.fillRect(0, 0, w, h);
  }

  function step(now) {
    var dt = Math.min(0.05, (now - last) / 1000 || 0.016);
    last = now;
    var before = shown;
    shown += (minutes - shown) * Math.min(1, dt * 12);
    speed += (shown - before) / 90;
    speed *= Math.exp(-dt * 2.6);
    travelled += speed * dt * 2.2;
    draw();
    if (Math.abs(speed) > 0.004 || Math.abs(minutes - shown) > 0.5) {
      frame = requestAnimationFrame(step);
    } else {
      shown = minutes;
      speed = 0;
      frame = 0;
    }
  }

  function go() {
    if (reduce.matches) {
      shown = minutes;
      travelled = minutes / 90;
      speed = 0;
      draw();
    } else if (!frame) {
      last = performance.now();
      frame = requestAnimationFrame(step);
    }
  }

  function read() {
    minutes = +input.value;
    var now = hours[Math.floor(minutes / 60)];
    hours.forEach(function (hour) { hour.classList.toggle("is-now", hour === now); });
    var clock = now.querySelector(".hour-number").textContent + ":" + String(minutes % 60).padStart(2, "0");
    input.setAttribute("aria-valuetext", clock + ", " + now.querySelector(".hour-side").textContent + ": " + now.querySelector(".hour-what").textContent);
  }

  input.addEventListener("input", function () { read(); go(); });

  // The arrow keys go by the hour; dragging goes by five minutes.
  input.addEventListener("keydown", function (event) {
    var way = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[event.key];
    if (!way) return;
    event.preventDefault();
    input.value = Math.floor(minutes / 60) * 60 + way * 60;
    read();
    go();
  });

  // Out of sight: stop. Back in sight: it already stands where the slider is.
  new IntersectionObserver(function (entries) {
    if (entries[0].isIntersecting || !frame) return;
    cancelAnimationFrame(frame);
    frame = 0;
    shown = minutes;
    speed = 0;
    draw();
  }).observe(stage);

  new ResizeObserver(function () {
    canvas.width = Math.max(1, Math.round(stage.clientWidth * SCALE));
    canvas.height = Math.max(1, Math.round(stage.clientHeight * SCALE));
    if (!frame) draw();
  }).observe(stage);

  // The browser may remember where the slider stood. One push on arrival, then the city slows down.
  read();
  shown = minutes;
  speed = reduce.matches ? 0 : 0.9;
  go();
})();
