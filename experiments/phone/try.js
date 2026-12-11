// What a phone's browser gives the page, made up in a desktop browser for `phone_device.py page` (TODO T54), which has
// Playwright run this before the page's own script: the camera is a picture drawn into a canvas, the microphone a
// tone of 1 kHz at half of full scale, and the phone is held up at 60 degrees, its top to the north, sixty times a
// second, with the web's signs. Motion is granted as iOS grants it when asked in a tap. Nothing asks the browser for a
// real camera or microphone, so nothing is opened and nobody is asked. The position is the browser's own, which
// Playwright sets.
(() => {
  const picture = new Image();
  picture.src = "__PICTURE__";                             // a JPEG's data URL, put in by phone_device.py

  function camera() {
    const canvas = document.createElement("canvas");
    canvas.width = 720;
    canvas.height = 1280;
    const context = canvas.getContext("2d");
    const draw = () => {
      context.fillStyle = "#fff";
      context.fillRect(0, 0, canvas.width, canvas.height);
      if (picture.complete && picture.naturalWidth) context.drawImage(picture, 0, 0, canvas.width, canvas.height);
    };
    draw();
    setInterval(draw, 1000 / 15);
    return canvas.captureStream(15);
  }

  function microphone() {
    const context = new AudioContext();
    const tone = context.createOscillator(), gain = context.createGain(), out = context.createMediaStreamDestination();
    tone.frequency.value = 1000;
    gain.gain.value = 0.5;
    tone.connect(gain).connect(out);
    tone.start();
    context.resume();
    return out.stream;
  }

  const asked = async what => {
    console.info("try.js: the page asked for " + Object.keys(what || {}).filter(kind => what[kind]).join(" and "));
    const stream = new MediaStream();
    if (what && what.video) camera().getVideoTracks().forEach(track => stream.addTrack(track));
    if (what && what.audio) microphone().getAudioTracks().forEach(track => stream.addTrack(track));
    return stream;
  };
  // In place before the page asks: WebKit may give the page navigator.mediaDevices only after this runs (`phone-page-4`
  // found its real getUserMedia waiting for an answer), so again once the document is read and at the tap itself,
  // before the page's own handler.
  const standIn = () => {
    if (window.MediaDevices && MediaDevices.prototype.getUserMedia !== asked) MediaDevices.prototype.getUserMedia = asked;
    if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia !== asked) navigator.mediaDevices.getUserMedia = asked;
  };
  standIn();
  document.addEventListener("DOMContentLoaded", standIn);
  addEventListener("click", standIn, true);
  console.info("try.js: in place; navigator.mediaDevices " + (navigator.mediaDevices ? "was there" : "was not there yet"));

  // An event with the fields a phone's has, by its constructor where the browser has one.
  function event(type, Kind, fields) {
    try {
      return new Kind(type, fields);
    } catch (error) {
      const made = new Event(type);
      for (const [name, value] of Object.entries(fields)) Object.defineProperty(made, name, {value});
      return made;
    }
  }

  for (const Kind of [window.DeviceMotionEvent, window.DeviceOrientationEvent]) {
    if (Kind) Kind.requestPermission = async () => "granted";
  }
  const g = 9.80665, pitch = 60 * Math.PI / 180;
  setInterval(() => {
    dispatchEvent(event("deviceorientation", window.DeviceOrientationEvent || Event, {alpha: 0, beta: 60, gamma: 0, absolute: false}));
    dispatchEvent(event("devicemotion", window.DeviceMotionEvent || Event,
                        {acceleration: {x: 0, y: 0, z: 0}, accelerationIncludingGravity: {x: 0, y: g * Math.sin(pitch), z: g * Math.cos(pitch)},
                         rotationRate: {alpha: 0, beta: 0, gamma: 0}, interval: 16}));
  }, 1000 / 60);
})();
