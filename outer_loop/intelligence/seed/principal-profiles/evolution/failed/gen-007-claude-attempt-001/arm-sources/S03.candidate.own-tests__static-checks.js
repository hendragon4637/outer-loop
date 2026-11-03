const fs=require('fs'),assert=require('assert');
const h=fs.readFileSync(__dirname+'/../index.html','utf8');
console.log('bytes',Buffer.byteLength(h),'(limit 81920)');assert(Buffer.byteLength(h)<81920);
assert(!/https?:\/\/|<link|<img|@import|url\(|src=|fetch\(|XMLHttpRequest|localStorage/.test(h),'external/storage refs');
for(const id of ['reminder-list-missed','reminder-list-upcoming','reminder','action-taken','action-snooze','action-skip','confirm-skip','cancel-skip','undo','empty-state','status'])assert(h.includes('data-testid="'+id+'"')||h.includes("btn('"+id+"'")||h.includes("'"+id+"'"),id);
console.log('static OK');
