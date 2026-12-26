import {createServer} from "node:http";
import {createRequire} from "node:module";
import {pathToFileURL} from "node:url";
import {resolve} from "node:path";

const [file, modelId, runtimeDirectory, threadCount] = process.argv.slice(2);
const require = createRequire(resolve(runtimeDirectory, "package.json"));
const {getLlama,LlamaCompletion,QwenChatWrapper} =
  await import(pathToFileURL(require.resolve("node-llama-cpp")).href);
const threads = Number(threadCount);
const llama = await getLlama({gpu:false, build:"never", skipDownload:true, maxThreads:threads, progressLogs:false});
try {
  const model = await llama.loadModel({modelPath:file});
  const context = await model.createContext({contextSize:4096, threads, sequences:1});
  const completion = new LlamaCompletion({contextSequence:context.getSequence()});
  const wrapper = new QwenChatWrapper({variation:modelId.includes("3.5")?"3.5":"3",thoughts:"discourage"});
  let busy = false;
  const server = createServer(async (req,res)=>{
    const send=(status,body)=>{
      res.writeHead(status,{"Content-Type":"application/json","Cache-Control":"no-store"});
      res.end(JSON.stringify(body));
    };
    if (req.method!=="POST" || req.url!=="/v1/chat/completions" || req.headers.host!=="127.0.0.1:"+server.address().port || req.headers.origin) return send(404,{error:"not_found"});
    if (busy) return send(429,{error:"busy"});
    busy = true;
    try {
      let raw = "";
      for await (const chunk of req.setEncoding("utf8")) {
        raw += chunk;
        if (raw.length>20000) return send(413,{error:"size"});
      }
      const {messages,response_format,model:requestModel,max_tokens} = JSON.parse(raw);
      if (requestModel!==modelId || !Array.isArray(messages) || messages.length!==2 ||
          !Number.isInteger(max_tokens) || max_tokens<1 || max_tokens>256) return send(400,{error:"request"});
      const {contextText} = wrapper.generateContextState({chatHistory:[
        {type:"system",text:messages[0].content},{type:"user",text:messages[1].content},{type:"model",response:[]}
      ]});
      const prompt = contextText.tokenize(model.tokenizer);
      if (prompt.length+max_tokens>=4096) return send(400,{error:"context"});
      const grammar = await llama.createGrammarForJsonSchema(response_format.json_schema.schema);
      let outputTokens=0;
      const answer=await completion.generateCompletion(prompt,{
        grammar,temperature:0,maxTokens:max_tokens,disableContextShift:true,
        signal:AbortSignal.timeout(90000),onToken:tokens=>{outputTokens+=tokens.length;},
      });
      const parsed = (()=>{try{return JSON.parse(answer);}catch{return null;}})();
      send(200,{model:modelId,provider:"localhost llama.cpp",choices:[{message:{content:answer},finish_reason:parsed?"stop":"length"}],
        usage:{prompt_tokens:prompt.length,completion_tokens:outputTokens,total_tokens:prompt.length+outputTokens},
        peak_kib:process.resourceUsage().maxRSS});
    } catch { send(500,{error:"inference"}); }
    finally {busy=false;}
  });
  server.listen(0,"127.0.0.1",()=>console.log("READY "+server.address().port));
  process.stdin.resume();
  await new Promise(resolve=>process.stdin.once("end",()=>{server.close(resolve);server.closeAllConnections();}));
} finally { await llama.dispose(); }
