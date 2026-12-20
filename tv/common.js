/* The board's Google sheet (the admin script, Code.gs): used by every screen that was not given another
   one (?sheet=…) — so the TV app, which opens the board without a link, shows it too. Reading only;
   changes need the admin password. */
const TV_DEFAULT_SHEET = 'https://script.google.com/macros/s/AKfycbxDvcJ2z_SaZ1HlbSPglPLy97rR3OTTX7dS8B7TrV3B-XHWN84IPXZlhQgUC5PyBOkr/exec';

/* Shared by the TV board (/tv/) and its admin page (/tv/admin.html): the places to choose from.
   Jerusalem and Tel Aviv first, the rest in alphabetical order. */
const TV_CITIES = (function(){
  const first = [{ name: 'ירושלים', lat: 31.7683, lon: 35.2137 }, { name: 'תל אביב', lat: 32.0853, lon: 34.7818 }];
  const rest = [
    { name: 'חיפה', lat: 32.7940, lon: 34.9896 }, { name: 'באר שבע', lat: 31.2518, lon: 34.7913 },
    { name: 'בני ברק', lat: 32.0807, lon: 34.8338 }, { name: 'פתח תקווה', lat: 32.0840, lon: 34.8878 },
    { name: 'בית שמש', lat: 31.7470, lon: 34.9881 }, { name: 'מודיעין עילית', lat: 31.9333, lon: 35.0417 },
    { name: 'ביתר עילית', lat: 31.6960, lon: 35.1150 }, { name: 'אלעד', lat: 32.0522, lon: 34.9511 },
    { name: 'אשדוד', lat: 31.8044, lon: 34.6553 }, { name: 'נתניה', lat: 32.3215, lon: 34.8532 },
    { name: 'ראשון לציון', lat: 31.9730, lon: 34.7925 }, { name: 'רחובות', lat: 31.8928, lon: 34.8113 },
    { name: 'מודיעין', lat: 31.8980, lon: 35.0104 }, { name: 'צפת', lat: 32.9646, lon: 35.4960 },
    { name: 'טבריה', lat: 32.7922, lon: 35.5312 }, { name: 'אשקלון', lat: 31.6688, lon: 34.5743 },
    { name: 'קרית גת', lat: 31.6100, lon: 34.7642 }, { name: 'אילת', lat: 29.5577, lon: 34.9519 },
    { name: 'נתיבות', lat: 31.4231, lon: 34.5886 }, { name: 'כפר מימון', lat: 31.4436, lon: 34.5414 },
    { name: 'תושיה', lat: 31.4296, lon: 34.5321 }
  ];
  rest.sort((a, b) => a.name.localeCompare(b.name, 'he'));
  return first.concat(rest);
})();

/* ---------- QR code at the top of the board (premium look) ----------
   The sheet's row "הגדרה, קוד QR, <value>": a link (the board draws its code), an uploaded picture
   (data:image/…, kept in the cell), or "ללא" to hide it. No row: a code to the site. */
/* The synagogue's nusach, from the sheet's row "הגדרה, נוסח, …" (the admin page) — what the prayer card says
   (Avinu Malkenu on fasts, "ברך עלינו", Anenu in Shacharit …). No row: Ashkenaz, as before. */
const TV_NUSACHIM = [['ashkenaz', 'אשכנז'], ['sefard', 'ספרד'], ['edot', 'עדות המזרח'], ['chabad', 'חב״ד'], ['baladi', 'תימן (בלדי)']];
function tvNusachParse(value){
  const v = String(value || '');
  if(/תימ|בלדי|baladi/i.test(v)) return 'baladi';
  if(/עדות|מזרח|edot/i.test(v)) return 'edot';
  if(/חב.?ד|chabad/i.test(v)) return 'chabad';
  if(/ספרד|sefard/i.test(v)) return 'sefard';
  return 'ashkenaz';
}
function tvNusachHe(key){ return (TV_NUSACHIM.find(n => n[0] === key) || TV_NUSACHIM[0])[1]; }

/* A lesson's teacher is kept in the same cell as its name, after " | " ("דף יומי | הרב משה כהן"),
   so the sheet keeps its four columns (and the admin script needs no change). */
function tvLessonSplit(cell){
  const s = String(cell || ''), i = s.indexOf('|');
  return i === -1 ? { name: s.trim(), by: '' } : { name: s.slice(0, i).trim(), by: s.slice(i + 1).trim() };
}
function tvLessonJoin(name, by){ return String(name || '').trim() + (String(by || '').trim() ? ' | ' + String(by).trim() : ''); }

/* Weekday Mincha and Maariv set by the day's times land on a round 5 minutes, also with no offset
   ("ערבית — צאת" 17:01 → 17:05). Always to the safe side of the time it hangs on: before sunset, earlier;
   after any other time (nightfall, Mincha Gedola, Plag …), later. With an offset they are rounded already. */
function tvRound5(name, t, anchor){
  if(!t || !/מנחה|ערבית|מעריב/.test(name || '')) return t;
  const step = 5 * 60000;
  // (the time comes rounded up to the minute, so before sunset it steps back from just under it)
  return new Date(/^שקיע/.test(anchor || '') ? Math.floor((t - 59999) / step) * step : Math.ceil(t / step) * step);
}
function tvRound5Item(name, value, r){
  const v = String(value || '').trim();
  if(!r || !r.time || /^\d{1,2}[:.]\d{2}/.test(v)) return r;                 // a fixed hour stays as written
  const m = v.match(/^(.+?)\s*([+-])\s*(\d+)$/);
  if(m && +m[3]) return r;                                                   // with an offset: rounded already
  return Object.assign({}, r, { time: tvRound5(name, r.time, m ? m[1].trim() : v) });
}

const TV_QR_DEFAULT = 'https://www.limood.org.il';
function tvQrParse(value){
  const v = String(value == null ? '' : value).trim();
  if(/^(ללא|לא|no|off)$/i.test(v)) return { mode: 'off' };
  if(/^data:image\/(png|jpeg|gif|webp);base64,[A-Za-z0-9+\/=]+$/.test(v)) return { mode: 'image', image: v };
  return { mode: 'link', link: v || TV_QR_DEFAULT };
}
/* the code of a link (or any text) as an SVG — dark squares on white, so every phone reads it */
function tvQrSvg(text){
  if(typeof qrcode !== 'function') return '';
  try{
    qrcode.stringToBytes = qrcode.stringToBytesFuncs['UTF-8'];
    const qr = qrcode(0, 'M'); qr.addData(String(text)); qr.make();
    const n = qr.getModuleCount(), q = 2;          // a quiet zone of 2 modules
    let d = '';
    for(let r = 0; r < n; r++) for(let c = 0; c < n; c++) if(qr.isDark(r, c)) d += 'M' + (c + q) + ' ' + (r + q) + 'h1v1h-1z';
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + (n + 2 * q) + ' ' + (n + 2 * q) + '" shape-rendering="crispEdges" role="img" aria-label="קוד QR">' +
      '<rect width="100%" height="100%" fill="#fff"/><path fill="#000" d="' + d + '"/></svg>';
  }catch(e){ return ''; }
}
