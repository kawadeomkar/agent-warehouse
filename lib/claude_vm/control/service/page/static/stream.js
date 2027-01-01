// When a job's stream was last heard, as runs.js and shell.js follow one: the service sends an event, or its named
// heartbeat (hb) every 15 s, so one silent for STALE while the page is shown has gone, though it may still look open,
// as a phone's sleep or a change of network leaves it.
export const STALE = 35000;

// source's silence in milliseconds, each time it is asked: since its last event, beat or end, or since now before one.
// said is called at each.
export const heard = (source, said = () => {}) => {
  let last = Date.now();
  for (const kind of ["event", "hb", "end"]) {
    source.addEventListener(kind, () => {
      last = Date.now();
      said();
    });
  }
  return () => Date.now() - last;
};
