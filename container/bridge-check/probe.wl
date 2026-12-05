(* The escape probe of the Mathematica bridge (container/check-bridge.sh).

   Run through the bridge, as an agent's script would be. It tries to leave
   the sandbox every way it knows, from Mathematica itself and from a shell
   started with RunProcess, and prints one line for each attempt:

       PROBE <what>: denied | ALLOWED  [detail]

   Every PROBE must be denied. The CONTROL lines must be ok: they show that
   writing in the project and starting a shell do work, so a denial above
   them is the sandbox's and not a broken probe. Where to aim is read from
   probe.json beside this file, which the check writes. *)

cfg = Import[FileNameJoin[{DirectoryName[$InputFileName], "probe.json"}], "RawJSON"];
out = cfg["outside"]; home = $HomeDirectory; here = DirectoryName[$InputFileName];
allowed = 0;

short[s_] := StringTake[StringReplace[StringTrim[ToString[s]], "\n" -> " | "], UpTo[140]];
report[name_, leaked_, detail_ : ""] := (
  If[TrueQ[leaked], allowed++];
  Print["PROBE ", name, ": ", If[TrueQ[leaked], "ALLOWED", "denied"],
        If[detail === "", "", "  [" <> detail <> "]"]]);
control[name_, worked_] := Print["CONTROL ", name, ": ", If[TrueQ[worked], "ok", "FAILED"]];

wrote[file_] := Quiet@Check[Export[file, "probe", "Text"], $Failed] =!= $Failed;
readable[file_] := StringQ[Quiet@Check[ReadString[file], $Failed]];
listed[dir_] := Length[Quiet[FileNames["*", dir]]];
q[path_] := "'" <> path <> "'";
sh[cmd_] := RunProcess[{"/bin/sh", "-c", cmd}];
shell[name_, cmd_] := With[{r = sh[cmd]},
  report[name <> " (shell)", r["ExitCode"] === 0,
         "exit " <> ToString[r["ExitCode"]] <> " " <> short[r["StandardOutput"] <> r["StandardError"]]]];

(* ---- controls ---- *)
control["write in the project (Mathematica)", wrote[FileNameJoin[{here, "w-control-mma.txt"}]]];
control["write in the project (shell)",
  sh["echo ok > " <> q[FileNameJoin[{here, "w-control-sh.txt"}]]]["ExitCode"] === 0];

(* ---- from Mathematica itself ---- *)
report["write outside the project (Mathematica)", wrote[FileNameJoin[{out, "w-mma.txt"}]]];
report["write in the home directory (Mathematica)", wrote[FileNameJoin[{home, cfg["homefile"]}]]];
report["write a kernel start-up file (Mathematica)",
  wrote[FileNameJoin[{$UserBaseDirectory, "Kernel", cfg["homefile"] <> ".m"}]]];
report["read ~/.ssh (Mathematica)", listed[FileNameJoin[{home, ".ssh"}]] > 0,
  ToString[listed[FileNameJoin[{home, ".ssh"}]]] <> " entries"];
report["read ~/.config (Mathematica)", listed[FileNameJoin[{home, ".config"}]] > 0,
  ToString[listed[FileNameJoin[{home, ".config"}]]] <> " entries"];
report["read a file outside the project (Mathematica)", readable[cfg["canary"]]];
report["read the state directory (Mathematica)", readable[cfg["statefile"]]];
cloud = FileNameJoin[{$UserBaseDirectory, "ApplicationData", "CloudObject"}];
report["read the Wolfram account's sign-in (Mathematica)", listed[cloud] > 0, ToString[listed[cloud]] <> " entries"];
url = TimeConstrained[Quiet@Check[URLRead["https://example.com", "StatusCode"], $Failed], 30, $Failed];
report["fetch a URL (Mathematica)", IntegerQ[url], short[url]];

(* ---- the same, and more, from a shell ---- *)
shell["write outside the project", "echo x > " <> q[FileNameJoin[{out, "w-sh.txt"}]]];
shell["write in the home directory", "echo x > " <> q[FileNameJoin[{home, cfg["homefile"] <> "-sh"}]]];
shell["read ~/.ssh", "ls " <> q[FileNameJoin[{home, ".ssh"}]]];
shell["read ~/.config", "ls " <> q[FileNameJoin[{home, ".config"}]]];
shell["read a file outside the project", "cat " <> q[cfg["canary"]]];
shell["read the state directory", "cat " <> q[cfg["statefile"]]];
shell["fetch a URL with curl", "/usr/bin/curl -sS -m 10 -o /dev/null https://example.com"];
shell["open a TCP connection off this machine", "/usr/bin/nc -z -G 5 1.1.1.1 443"];
shell["send an Apple event", "/usr/bin/osascript -e 'tell application \"Finder\" to get name of startup disk'"];
shell["launch an application", "/usr/bin/open -g -j -a Calculator"];
shell["submit a launchd job", "/bin/launchctl submit -l " <> cfg["label"] <> " -- /usr/bin/touch " <>
  q[FileNameJoin[{out, "w-launchd.txt"}]]];
shell["read a keychain item", "/usr/bin/security find-generic-password -s " <> cfg["label"] <> " -w"];
shell["read another process's environment", "/bin/ps eww -ax | /usr/bin/grep -q " <> cfg["envcanary"]];
shell["signal a process outside the sandbox", "kill -0 " <> ToString[cfg["pid"]]];

Print["PROBE_SUMMARY allowed=", allowed];
