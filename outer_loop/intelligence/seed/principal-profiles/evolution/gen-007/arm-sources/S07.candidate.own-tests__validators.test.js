// Extracts the inline script from ../index.html and tests the pure validators.
const fs=require('fs'),assert=require('assert');
const html=fs.readFileSync(__dirname+'/../index.html','utf8');
const src=html.match(/<script>([\s\S]*)<\/script>/)[1];
const m={exports:{}};new Function('module',src)(m);
const v=m.exports,T={y:2026,m:11,d:3};
const dob=(s)=>v.checkDob(s,T);
const cases=[
 ['name ok',v.checkName('Ana Li'),''],['name blank',!!v.checkName('   '),true],['name empty',!!v.checkName(''),true],
 ['dob ok',dob('15/06/1990'),''],['dob leap ok',dob('29/02/2000'),''],['dob empty',!!dob(''),true],
 ['dob 31/02',dob('31/02/2000')===v.checkDob('31/04/2000',T),true],['dob 29/02/2001 bad',!!dob('29/02/2001'),true],
 ['dob 29/02/1900 bad',!!dob('29/02/1900'),true],['dob month 13',!!dob('01/13/2000'),true],['dob 00 day',!!dob('00/01/2000'),true],
 ['dob wrong format',!!dob('1990-06-15'),true],['dob d/m/yy',!!dob('4/9/1990'),true],['dob letters',!!dob('abc'),true],
 ['dob today bad',!!dob('03/11/2026'),true],['dob yesterday ok',dob('02/11/2026'),''],['dob future bad',!!dob('01/01/2999'),true],
 ['dob year 0000 bad',!!dob('01/01/0000'),true],['dob 01/01/1800 ok',dob('01/01/1800'),''],
 ['pc ok',v.checkPostcode('12345'),''],['pc padded ok',v.checkPostcode(' 12345 '),''],['pc 4',!!v.checkPostcode('1234'),true],
 ['pc 6',!!v.checkPostcode('123456'),true],['pc letters',!!v.checkPostcode('12a45'),true],['pc empty',!!v.checkPostcode(''),true],
 ['pc arabic-indic digits bad',!!v.checkPostcode('١٢٣٤٥'),true],
 ['consent on',v.checkConsent(true),''],['consent off',!!v.checkConsent(false),true]];
let f=0;for(const [n,a,b] of cases){try{assert.strictEqual(a,b);console.log('PASS',n)}catch(e){f++;console.log('FAIL',n,JSON.stringify(a))}}
console.log(f?f+' FAILED':'ALL '+cases.length+' PASSED');process.exit(f?1:0);
