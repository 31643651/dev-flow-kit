#!/usr/bin/env node
'use strict';
// dev-flow-kit Node CLI 入口
const { main } = require('../lib/commands.js');

main(process.argv.slice(2)).then((code) => {
  process.exitCode = typeof code === 'number' ? code : 0;
}).catch((err) => {
  console.error(`错误：${err && err.message ? err.message : err}`);
  process.exitCode = 1;
});
