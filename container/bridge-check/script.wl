(* A script of the kind heptapod's RunWolframScript writes: it computes, prints
   a marked result, and writes a file beside itself. *)
value = N[Integrate[Exp[-x^2], {x, 0, Infinity}], 12];
Print["NUMERICAL_RESULT[gaussian]: ", value];
Export[FileNameJoin[{DirectoryName[$InputFileName], "script-result.txt"}],
  "gaussian " <> ToString[value] <> " from Wolfram " <> ToString[$VersionNumber], "Text"];
Print["STATUS: complete"];
