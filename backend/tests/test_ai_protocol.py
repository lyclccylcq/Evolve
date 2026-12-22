"""Real SDK serialization over MockTransport only; no real provider or API key."""
import copy
import json
import os
import unittest
from types import SimpleNamespace as NS
from unittest import mock
import httpx
from app import ai_config, ai_protocol as protocol


def chat_response(text='synthetic reply', calls=None, reasoning=None):
    message={'role':'assistant','content':text}
    if calls is not None: message['tool_calls']=calls
    if reasoning is not None: message['reasoning_content']=reasoning
    return {'id':'chatcmpl-synthetic','object':'chat.completion','created':1,'model':'personal-model',
            'choices':[{'index':0,'message':message,'finish_reason':'tool_calls' if calls else 'stop'}]}


def function(name='check',call_id='call-synthetic',args='{"ok":true}'):
    return {'id':call_id,'type':'function','function':{'name':name,'arguments':args}}


class ProtocolTests(unittest.TestCase):
    def config(self,kind='chat_completions',vision=False):
        return ai_config.Config('https://api.example.com/v1/','personal-model',kind,'personal-synthetic-key',vision)

    def execute(self,config,reply,messages=None,**kwargs):
        captured=[]
        def handle(request):
            captured.append((str(request.url),dict(request.headers),json.loads(request.content)))
            return httpx.Response(200,json=reply)
        with mock.patch.object(protocol,'http_client',side_effect=lambda _:httpx.Client(transport=httpx.MockTransport(handle),trust_env=False)):
            response=protocol.complete(config,messages or [{'role':'user','content':'synthetic'}],**kwargs)
        return response,captured[0]

    def test_deepseek_probe_and_real_coach_flow_over_mock_transport(self):
        from .support import WEEK, ai, fresh_db, plan, svc
        fresh_db()
        config = ai_config.Config(ai_config.normalize_url("https://API.DEEPSEEK.COM:443"), "deepseek-flash",
                                  "chat_completions", "synthetic", True)
        ai_config.save(config)
        create = plan("mutate", [{"tool": "set_program", "long_term": True, "summary": "制定周计划",
                                  "args": {"name": "模拟周计划", "description": "测试", "days": WEEK}}])
        read = plan("read_only")
        replies = iter([
            chat_response("", [function("evolve_connection_check")]),
            chat_response("", [function("plan_actions", args=read.output[-1].arguments)]),
            chat_response("可以先从热身开始。"),
            chat_response("", [function("plan_actions", args=create.output[-1].arguments)]),
        ])
        requests = []

        def serve(req):
            body = json.loads(req.content)
            requests.append((str(req.url), body))
            if body.get("thinking") != {"type": "disabled"}:
                return httpx.Response(400, json={"error": {"message": "unsupported tool_choice"}})
            return httpx.Response(200, json=next(replies))

        with mock.patch.object(protocol, "http_client", side_effect=lambda _: httpx.Client(
                transport=httpx.MockTransport(serve), trust_env=False)):
            self.assertTrue(protocol.probe(config)["ok"])
            self.assertFalse(ai.chat("coach", "该怎么热身？")["changed"])
            self.assertTrue(ai.chat("coach", "制定并保存以后每周执行的七天周计划。")["changed"])
        self.assertEqual("模拟周计划", svc.get_active_program()["name"])
        self.assertEqual(len(requests), 4)
        for url, body in requests:
            self.assertEqual(url, "https://api.deepseek.com/chat/completions")
            self.assertEqual(body["model"], "deepseek-flash")
            self.assertNotIn("parallel_tool_calls", body)
        probe, read_call, answer, write_call = [body for _, body in requests]
        self.assertEqual(probe["messages"][0]["content"][-1]["type"], "image_url")
        self.assertEqual(probe["tool_choice"]["function"]["name"], "evolve_connection_check")
        self.assertEqual(read_call["tool_choice"]["function"]["name"], "plan_actions")
        self.assertEqual(write_call["tool_choice"], read_call["tool_choice"])
        self.assertEqual(answer["tool_choice"], "auto")
        self.assertTrue(any(m.get("tool_call_id") == "call-synthetic" for m in answer["messages"]))

    def test_official_deepseek_dialects_and_compatible_gateways_stay_separate(self):
        tool = {"type": "function", "name": "check", "parameters": {"type": "object"}}
        options = dict(tools=[tool], tool_choice={"type": "function", "name": "check"}, parallel_tool_calls=False)
        cfg = ai_config.Config("https://api.deepseek.com/", "deepseek-v4-pro", "responses", "synthetic")
        reply = {"id": "resp-1", "object": "response", "created_at": 1, "status": "completed",
                 "model": cfg.model, "output": []}
        _, (url, _, body) = self.execute(cfg, reply, **options)
        self.assertEqual(url, cfg.base_url + "responses")
        self.assertEqual(body["reasoning"], {"effort": "none"})
        self.assertFalse(body["store"])
        self.assertNotIn("include", body)
        self.assertNotIn("thinking", body)
        self.assertNotIn("parallel_tool_calls", body)
        for host in ("api.deepseek.com", "api.deepseek.com.example.org", "example.org"):
            cfg = ai_config.Config("https://" + host + "/v1/", "deepseek-flash", "chat_completions", "synthetic")
            _, (_, _, body) = self.execute(cfg, chat_response(), **options)
            if host == "api.deepseek.com":
                self.assertEqual(body["thinking"], {"type": "disabled"})
                self.assertNotIn("parallel_tool_calls", body)
            else:
                self.assertNotIn("thinking", body)
                self.assertFalse(body["parallel_tool_calls"])
            _, (_, _, plain) = self.execute(cfg, chat_response())
            self.assertNotIn("thinking", plain)

    def test_chat_uses_personal_endpoint_key_and_model_with_standard_tool_shape(self):
        tool={'type':'function','name':'check','parameters':{'type':'object'},'strict':True}
        result,(url,headers,body)=self.execute(self.config(),chat_response('',[function()]),tools=[tool],
                            tool_choice={'type':'function','name':'check'},max_output_tokens=500)
        self.assertEqual(url,'https://api.example.com/v1/chat/completions')
        self.assertEqual(headers['authorization'],'Bearer personal-synthetic-key')
        self.assertEqual(body['model'],'personal-model'); self.assertEqual(body['max_tokens'],500)
        self.assertEqual(body['tool_choice'],{'type':'function','function':{'name':'check'}})
        self.assertEqual(body['tools'][0],{'type':'function','function':{'name':'check','parameters':{'type':'object'}}})
        self.assertEqual(result.output[1].call_id,'call-synthetic')

    def test_explicit_personal_key_does_not_inherit_platform_key_or_project_context(self):
        with mock.patch.dict(os.environ,{'OPENAI_API_KEY':'platform-synthetic-key','OPENAI_ADMIN_KEY':'platform-synthetic-admin',
                                         'OPENAI_ORG_ID':'platform-synthetic-org','OPENAI_PROJECT_ID':'platform-synthetic-project'}):
            result,(url,headers,body)=self.execute(self.config(),chat_response())
        self.assertEqual(headers['authorization'],'Bearer personal-synthetic-key')
        self.assertFalse(any('platform-synthetic' in value for value in headers.values()))

    def test_chat_second_round_preserves_exact_call_ids_results_and_reasoning(self):
        first,_=self.execute(self.config(),chat_response('',[function('one','id-one'),function('two','id-two')],reasoning='synthetic reasoning'))
        messages=[{'role':'user','content':'synthetic'},*first.output,
                  {'type':'function_call_output','call_id':'id-one','output':'{"ok":1}'},
                  {'type':'function_call_output','call_id':'id-two','output':'{"ok":2}'}]
        before=copy.deepcopy(messages)
        second,(_,_,body)=self.execute(self.config(),chat_response('done'),messages)
        self.assertEqual(second.output_text,'done')
        assistant=body['messages'][1]; self.assertEqual(assistant['reasoning_content'],'synthetic reasoning')
        self.assertEqual([c['id'] for c in assistant['tool_calls']],['id-one','id-two'])
        self.assertEqual([m['tool_call_id'] for m in body['messages'][2:]],['id-one','id-two'])
        self.assertEqual(len([m for m in body['messages'] if m['role']=='assistant']),1)
        self.assertEqual(messages,before)

    def test_unbundled_function_calls_are_grouped_once(self):
        items=[NS(type='function_call',call_id='one',name='read',arguments='{}'),
               NS(type='function_call',call_id='two',name='read',arguments='{}'),
               {'type':'function_call_output','call_id':'one','output':'result'}]
        converted=protocol.chat_messages(items)
        self.assertEqual(len(converted),2);self.assertEqual(len(converted[0]['tool_calls']),2)

    def test_chat_text_and_image_parts_are_translated_without_modifying_content(self):
        messages=[{'role':'user','content':[{'type':'input_text','text':'synthetic'},
                   {'type':'input_image','image_url':'data:image/png;base64,synthetic'}]}]
        _,(_,_,body)=self.execute(self.config(vision=True),chat_response(),messages)
        self.assertEqual(body['messages'][0]['content'][0],{'type':'text','text':'synthetic'})
        self.assertEqual(body['messages'][0]['content'][1]['image_url']['url'],'data:image/png;base64,synthetic')

    def test_disabled_image_never_constructs_client(self):
        with mock.patch.object(protocol,'create_client') as client:
            with self.assertRaises(ai_config.AIConfigError):
                protocol.complete(self.config(),[{'role':'user','content':[{'type':'input_image'}]}])
        client.assert_not_called()

    def test_responses_keeps_native_items_store_false_and_explicit_personal_model(self):
        reply={'id':'resp-synthetic','object':'response','created_at':1,'status':'completed','model':'personal-model',
               'output':[{'type':'function_call','call_id':'response-call','id':'fc-synthetic','name':'check','arguments':'{"ok":true}'}]}
        result,(url,headers,body)=self.execute(self.config('responses'),reply,tools=[{'type':'function','name':'check','parameters':{'type':'object'}}])
        self.assertEqual(url,'https://api.example.com/v1/responses');self.assertFalse(body['store'])
        self.assertEqual(body['include'],['reasoning.encrypted_content']);self.assertEqual(body['model'],'personal-model')
        self.assertEqual(result.output[0].call_id,'response-call')

    def test_upstream_error_body_and_key_are_never_exposed(self):
        for code in [400,401,403,404,422,429,500,302]:
            def handle(request):return httpx.Response(code,json={'error':{'message':'personal-synthetic-key body-secret'}})
            with self.subTest(code=code), mock.patch.object(protocol,'http_client',side_effect=lambda _:httpx.Client(transport=httpx.MockTransport(handle))):
                with self.assertRaises(ai_config.AIConfigError) as error: protocol.complete(self.config(),[{'role':'user','content':'test'}])
                self.assertNotIn('personal-synthetic-key',str(error.exception));self.assertNotIn('body-secret',str(error.exception))

    def test_real_sdk_respects_chat_timeouts_without_replaying_on_failure(self):
        for kind in ("responses", "chat_completions"):
            for exc, phase, detail in [
                (httpx.ReadTimeout, "read", "回复超时"),
                (httpx.ConnectTimeout, "connect", "连接 AI 服务超时"),
                (httpx.WriteTimeout, "write", "发送到 AI 服务超时"),
                (httpx.PoolTimeout, "pool", "AI 服务超时"),
                (httpx.TimeoutException, "unknown", "AI 服务超时"),
            ]:
                seen = []

                def handle(request):
                    seen.append(request.extensions["timeout"])
                    raise exc("hidden-network-detail", request=request)

                with self.subTest(protocol=kind, phase=phase), \
                        mock.patch.object(protocol, "http_client", return_value=httpx.Client(transport=httpx.MockTransport(handle))), \
                        self.assertLogs(protocol.log, "WARNING") as logs, self.assertRaises(ai_config.AIConfigError) as failure:
                    protocol.complete(self.config(kind), [{"role": "user", "content": "hidden-question"}],
                                      timeout=protocol.chat_timeout(120))
                self.assertEqual(seen, [{"read": 120, "connect": 15, "write": 15, "pool": 15}])
                self.assertEqual((failure.exception.status, failure.exception.code), (502, "ai_connection_failed"))
                self.assertEqual(failure.exception.diagnosis, {
                    "connect": "ai_connect_timeout", "write": "ai_write_timeout",
                }.get(phase, "ai_timeout"))
                self.assertIn(detail, str(failure.exception))
                self.assertIn("phase=" + phase, logs.output[0])
                self.assertIn("elapsed_ms=", logs.output[0])
                for private in ("hidden-", "api.example.com", "personal-synthetic-key"):
                    self.assertNotIn(private, str(failure.exception) + "".join(logs.output))

    def test_length_and_provider_timeout_require_explicit_evidence(self):
        for status, code, expected in [
            (400, "context_length_exceeded", "长度限制"), (422, "input_too_long", "长度限制"),
            (413, None, "长度限制"), (400, "invalid_request_error", "接口参数"),
            (401, "context_length_exceeded", "拒绝"), (429, None, "限流"),
            (408, None, "响应超时"), (504, None, "响应超时"),
        ]:
            def handle(request):
                return httpx.Response(status, json={"error": {"code": code, "message": "private-error-message"}})

            with self.subTest(status=status, code=code), \
                    mock.patch.object(protocol, "http_client", return_value=httpx.Client(transport=httpx.MockTransport(handle))), \
                    self.assertLogs(protocol.log, "WARNING") as logs, self.assertRaises(ai_config.AIConfigError) as failure:
                protocol.complete(self.config(), [{"role": "user", "content": "hidden-question"}])
            self.assertIn(expected, str(failure.exception))
            self.assertEqual(failure.exception.diagnosis, {
                "长度限制": "ai_input_too_long", "接口参数": "ai_invalid_provider_config",
                "拒绝": "ai_credentials_rejected", "限流": "ai_rate_limited", "响应超时": "ai_timeout",
            }[expected])
            self.assertNotIn("private-error-message", str(failure.exception) + "".join(logs.output))

    def test_malformed_model_output_is_safe(self):
        for response in [NS(choices=[]),NS(choices=[NS(message=NS(content={'secret':'synthetic'},tool_calls=[]))])]:
            with self.assertRaises(ai_config.AIConfigError) as error: protocol.normalize_chat(response)
            self.assertNotIn('synthetic',str(error.exception))

    def test_probe_checks_a_harmless_tool_without_training_content_and_never_executes_it(self):
        response=NS(output=[NS(type='function_call',name='evolve_connection_check',arguments='{"ok":true}')])
        with mock.patch.object(protocol,'complete',return_value=response) as complete:
            result=protocol.probe(self.config(vision=True))
        self.assertTrue(result['ok']);self.assertTrue(result['vision'])
        config,messages=complete.call_args.args
        self.assertTrue(protocol.has_images(messages));self.assertIn('connection test',json.dumps(messages))
        self.assertNotIn('personal-synthetic-key',json.dumps(messages));self.assertEqual(complete.call_args.kwargs['tools'][0]['name'],'evolve_connection_check')

    def test_probe_rejects_plain_text_even_when_http_request_succeeded(self):
        with mock.patch.object(protocol,'complete',return_value=NS(output=[],output_text='OK')):
            with self.assertRaises(ai_config.AIConfigError) as error: protocol.probe(self.config())
        self.assertEqual(error.exception.code,'ai_tools_required')

    def test_probe_does_not_accept_numeric_true_as_a_boolean_capability_result(self):
        response=NS(output=[NS(type='function_call',name='evolve_connection_check',arguments='{"ok":1}')])
        with mock.patch.object(protocol,'complete',return_value=response):
            with self.assertRaises(ai_config.AIConfigError):protocol.probe(self.config())

    def test_duplicate_tool_call_ids_are_rejected(self):
        response=NS(choices=[NS(message=NS(content='',tool_calls=[NS(type='function',id='same',function=NS(name='check',arguments='{}'))]*2))])
        with self.assertRaises(ai_config.AIConfigError):protocol.normalize_chat(response)

    def test_repeated_connection_tests_are_rate_limited(self):
        protocol._probes.clear()
        response=NS(output=[NS(type='function_call',name='evolve_connection_check',arguments='{"ok":true}')])
        with mock.patch.object(protocol,'complete',return_value=response) as complete:
            for _ in range(5): protocol.probe(self.config())
            with self.assertRaises(ai_config.AIConfigError) as error: protocol.probe(self.config())
        self.assertEqual(complete.call_count,5);self.assertEqual(error.exception.status,429)
        protocol._probes.clear()
