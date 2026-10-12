"""Record command identities without retaining arguments or inline source code."""
import re


def basename(value):
    return str(value).replace('\\','/').rsplit('/',1)[-1]


def command_metadata(command):
    executable=basename(command[0]); tool=executable.lower().removesuffix('.exe')
    attrs={'is_process':True,'executable':executable,'argument_count':len(command)-1,
           'execution_kind':'command'}
    args=list(map(str,command[1:])); script=None
    if re.fullmatch(r'(pythonw?|pypy)(\d+(\.\d+)*)?|py',tool):
        index=0
        while index<len(args):
            arg=args[index]
            if arg=='-c':script='Inline Python';break
            if arg=='-m':
                if index+1<len(args) and re.fullmatch(r'[A-Za-z_]\w*(\.[A-Za-z_]\w*)*',args[index+1]):
                    script=args[index+1]+' (module)'
                break
            if arg in ('-W','-X'):index+=2;continue
            if arg=='--':index+=1;break
            if arg.startswith('-'):index+=1;continue
            break
        if script is None and index<len(args) and args[index].lower().endswith(('.py','.pyw')):
            script=basename(args[index])
    elif tool in ('pwsh','powershell'):
        for index,arg in enumerate(args):
            if arg.lower() in ('-command','-c','-encodedcommand','-ec'):
                script='Inline PowerShell';break
            if arg.lower() in ('-file','-f'):
                if index+1<len(args):script=basename(args[index+1])
                break
    elif tool in ('node','nodejs'):
        index=0
        while index<len(args):
            arg=args[index]
            if arg in ('-e','--eval','-p','--print'):
                script='Inline JavaScript';break
            if arg in ('-r','--require','--import','--loader'):
                index+=2;continue
            if arg=='--':
                index+=1
                if index<len(args) and args[index].lower().endswith(('.js','.mjs','.cjs')):script=basename(args[index])
                break
            if not arg.startswith('-'):
                if arg.lower().endswith(('.js','.mjs','.cjs')):script=basename(arg)
                break
            index+=1
    elif tool in ('bash','sh','zsh'):
        if args and args[0].startswith('-') and 'c' in args[0]:script='Inline shell'
        elif args and args[0].endswith('.sh'):script=basename(args[0])
    elif executable.lower().endswith(('.py','.pyw','.ps1','.sh','.js','.mjs','.cjs','.bat','.cmd')):
        script=executable
    # an agent launcher is not the agent: ollama launch claude --model X runs Claude on X.
    if tool == 'ollama' and args and args[0] == 'launch' and len(args) > 1:
        target = args[1].lower()
        model = None
        for index, arg in enumerate(args):
            if arg == '--model' and index + 1 < len(args): model = args[index + 1]
            elif arg.startswith('--model='): model = arg.split('=', 1)[1]
        attrs.update(executable=args[1], execution_kind='agent', agent=target)
        if model: attrs['model'] = model
        tool = target
        script = target + ((' · ' + model) if model else '')
    if script:
        attrs.update(script_name=script)
        if attrs.get('execution_kind') != 'agent': attrs['execution_kind'] = 'script'
    return attrs


def operation_attribution(event,scope):
    attrs=event.get('attributes',{});script=attrs.get('script_name')
    script=script if isinstance(script,str) and script else None
    executable=attrs.get('executable')
    executable=executable if isinstance(executable,str) and executable else None
    if event.get('category')=='process' or attrs.get('is_process') or attrs.get('execution_kind') in ('script','command'):
        work_type='Script' if script or attrs.get('execution_kind')=='script' else 'Command' if attrs.get('execution_kind')=='command' else 'Process'
        return work_type,script or (executable if work_type=='Command' else 'Not recorded')
    actor=attrs.get('actor',scope.get('actor'))
    return {'ai':'AI','human':'Human'}.get(actor,'Not recorded'),'—'
