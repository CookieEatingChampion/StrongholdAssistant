import {readFileSync,writeFileSync,renameSync} from 'node:fs';
import {sign,verify,createHash} from 'node:crypto';

const payload=readFileSync("out/payload.json");
const info=JSON.parse(payload);
const digest=createHash("sha256").update(readFileSync("out/model.zip")).digest("hex").toUpperCase();
if(info.Channel!=="alpha-win-v1" || info.Revision!==Number(process.env.GITHUB_RUN_NUMBER) || info.Digest!==digest)
    throw Error("Unexpected model payload");
const signature=sign("sha256",payload,process.env.DESKTOP_UPDATE_SIGNING_KEY);
if(!verify("sha256",payload,readFileSync("desktop/update-public.pem"),signature)) throw Error("Invalid signing key");
renameSync("out/model.zip","out/"+digest+".zip");
writeFileSync("out/manifest.json",JSON.stringify({payload:payload.toString("base64"),signature:signature.toString("base64")}));
