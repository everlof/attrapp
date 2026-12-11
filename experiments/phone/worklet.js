// The phone's microphone for attrapp (TODO T54): the page's AudioContext hands this its input 128 samples at a time,
// and it passes them on in pieces of a tenth of a second, one channel, at the context's own rate (sampleRate).
class Microphone extends AudioWorkletProcessor {
  constructor() {
    super();
    this.piece = new Float32Array(Math.round(sampleRate / 10));
    this.used = 0;
  }

  process(inputs) {
    const heard = inputs[0] && inputs[0][0];
    if (heard) {
      let at = 0;
      while (at < heard.length) {
        const taken = Math.min(heard.length - at, this.piece.length - this.used);
        this.piece.set(heard.subarray(at, at + taken), this.used);
        this.used += taken;
        at += taken;
        if (this.used === this.piece.length) {
          this.port.postMessage(this.piece);
          this.piece = new Float32Array(this.piece.length);
          this.used = 0;
        }
      }
    }
    return true;
  }
}

registerProcessor("attrapp-microphone", Microphone);
