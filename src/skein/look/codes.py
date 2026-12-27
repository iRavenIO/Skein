"""Why a problem with this code stops the work, and what to do when the problem itself does not
say it. docs/20 · Problem codes says what each code is."""

from __future__ import annotations

_LEVELS = "Indent with two spaces per level."
_RUNS = "See the runs with: skein runs"

CODES: dict[str, tuple[str, str]] = {
    # the text of a flow
    "S001": ("The level of a line is counted in spaces.", _LEVELS),
    "S002": ("Each level of a flow is two spaces deep.", _LEVELS),
    "S003": ("The rest of the file is read as text.", 'Close it with """ on its own line.'),
    "S004": ("A tag must be one word.", "Write the tag as REQUIRES [gpu], under the line."),
    "S010": ("A { starts a reference, and } ends it.", "Write the closing }."),
    "S011": ("A reference names a value.", "Write the name between { and }."),
    "S012": (
        "The parts of a name have letters, digits and _, with a dot between them.",
        "Correct the name between { and }.",
    ),
    "S020": (
        "Skein cannot tell where the flow goes on.",
        "Write RUN, GO, RETURN or FAIL as docs/20 shows.",
    ),
    "S030": (
        "Only lines that belong to a line stand under it.",
        "Remove the line, or move it one level up.",
    ),
    "S031": ("Two of them could say different things.", "Remove one of them."),
    "S032": ("A time needs a number and a unit.", "Write for example 10 s, 5 min or 2 h."),
    "S034": ("It has no meaning in this place.", "Move it under the line it belongs to."),
    "S035": ("A step takes one text.", "Remove one of the two doc strings."),
    "S036": ("A failed run goes to one place.", "Keep one ON [failed] under BACKGROUND."),
    "S037": ("One driver of a step works with one binding.", "Remove one of the WITH lines."),
    "S038": ("PER cannot cut or count its source this way.", "Correct the line under PER."),
    "S039": (
        "PER reads a list file row by row; any other file is cut by size.",
        "Add IN CHUNKS OF <size>, or name a list file.",
    ),
    "S040": ("What a line needs is written with REQUIRES.", "Run: skein migrate requires"),
    "S050": (
        "A line belongs to the line above it that is one level up.",
        "Indent it one level less, or remove it.",
    ),
    "S060": (
        "AND and BUT repeat the keyword of the step above.",
        "Start the block with GIVEN, WHEN or THEN.",
    ),
    "S061": (
        "A scenario ends with RETURN, so nothing after it would run.",
        "Move RETURN to the end.",
    ),
    "S062": ("A scenario is called by its name.", "Give each scenario its own name."),
    "S063": ("The first line says what the flow is.", "Write FLOW: <name> as the first line."),
    "S064": (
        "What holds for the whole flow stands in one place.",
        "Move the lines into one BACKGROUND.",
    ),
    "S065": ("BACKGROUND is read before the first line runs.", "Move the BACKGROUND block up."),
    "S066": (
        "The keyword says what kind of line it is.",
        "Start the line with a keyword, such as GIVEN.",
    ),
    "S067": ("One file holds one flow.", "Move the line or the flow to its own place."),
    "S068": ("A flow and a scenario are known by their names.", "Write the name after the colon."),
    "S069": ("Keywords are in capitals, so that they are seen.", "Write the keyword in capitals."),
    "S070": (
        "The marks { } and [ ] say what Skein reads; the rest is for people.",
        "Correct the marks of the line.",
    ),
    "S071": ("Only a step line goes on over several lines.", "Write it on one line, or remove it."),
    "S072": (
        "The lines of the flow stand before its scenarios.",
        "Move the line above the first SCENARIO.",
    ),
    "S073": (
        "The name is also used in references.",
        "Use letters, digits, spaces, _ and - in the name.",
    ),
    "S074": ("ON says when, and the GO under it says where to.", "Write one GO under each ON."),
    "S075": (
        "A route is taken when its condition holds.",
        "Write a condition such as [failed] or [score > 3].",
    ),
    "S076": ("PER says what an outline is repeated for.", "End the outline with one PER line."),
    "S077": (
        "Each row has one cell for each column of the header.",
        "Give the row its cells, with | at both ends.",
    ),
    "S078": ("A step takes a text or a table.", "Remove one of them."),
    "S079": ("Each value that is returned is read by its name.", "Give each value its own name."),
    "S080": (
        "It says how the whole scenario runs, so it stands once, at its end.",
        "Move it to the end of the scenario.",
    ),
    "S081": (
        "It is the number of passes at the same time.",
        "Write a whole number of 1 or more, as {4}.",
    ),
    "S082": (
        "OTHERWISE says what is done when the line above it has failed.",
        "Put it after the settings of the line and before ON.",
    ),
    # steps and names
    "P001": ("Skein cannot tell which step is meant.", "Change the sentence of one of the steps."),
    "P002": (
        "Each step line is the sentence of one step.",
        "See the sentences with: skein list steps",
    ),
    "P003": (
        "The words of the line and of the step differ.",
        "Write the line as the pattern of the step.",
    ),
    "P004": ("The step says which type it takes.", "Write a value of that type."),
    "P005": (
        "Without its text there is no flow to check or run.",
        "Give the path of a flow file that ends in .skein.",
    ),
    "P010": (
        "A name stands for one thing, so that a reference is clear.",
        "Give one of them another name.",
    ),
    "P011": ("The word has a meaning of its own in a flow.", "Choose another name."),
    "P012": ("A line of the flow reads this input.", "Give it with --input <name>=<value>."),
    "P013": (
        "Without a limit the flow could run in a circle for ever.",
        "Add AT MOST <n> TIMES to the GO line.",
    ),
    "P014": ("A scenario that calls itself does not end.", "Take the call out of the circle."),
    "P015": (
        "The step needs a driver, and the project does not say which.",
        "Add the driver to [drivers] in skein.toml.",
    ),
    "P016": (
        "The driver cannot do what the step asks for.",
        "Use a capability that the contract of the driver has.",
    ),
    "P017": (
        "The project reads its value from the environment.",
        "Set the variable, or name a file with --env.",
    ),
    "P018": (
        "Each line runs on an executor that has what it needs.",
        "Offer the tags in [executors], or change the line.",
    ),
    "P019": (
        "One line cannot have both settings.",
        "Remove one of the two tags, or give them the same setting.",
    ),
    "P020": ("A second try could do the same thing twice.", "Remove the retry."),
    "P021": (
        "The description says what the step does, in the catalog and in the docs.",
        "Add a doc string to the step.",
    ),
    "P022": (
        "REQUIRES names what an executor offers.",
        "Correct the tag, or offer it in [executors].",
    ),
    "P023": (
        "skein.lock says which step each line was checked with.",
        "Look at the change, then run: skein plan <flow> --lock",
    ),
    "P025": (
        "A step reaches the outside through a driver, so that a test can replace it.",
        "Move the call into a driver.",
    ),
    "P026": (
        "The route could never be taken as it is written.",
        "Name a code or an output of the step.",
    ),
    "P027": (
        "A secret in the file could be read by everyone who has the project.",
        "Remove it from [env] and set it in the environment.",
    ),
    "P028": (
        "A dry run needs a value for each output that later lines read.",
        "Declare dry_outputs on the step.",
    ),
    "P029": ("One line alone has no other lines to read from.", "Give the value with --input."),
    "P030": ("The step would not see the table.", "Remove the table."),
    "P031": ("The step says which values it takes.", "Change the value."),
    "P032": (
        "A cached result would leave out what the step does outside.",
        "Remove cache=True from the step.",
    ),
    "P033": (
        "A run stops after a line that it executes.",
        "Give the number or the name of a step line or a RUN line.",
    ),
    "P034": (
        "A run stops after a line that it executes.",
        "Give the number or the name of a step line or a RUN line.",
    ),
    "P035": (
        "The kept results would not fit the lines of today.",
        "Start a new run with: skein run <flow>",
    ),
    "P036": ("One says go on after a failure, the other says stop.", "Remove one of them."),
    "P037": ("The step would find nothing to read.", "Correct the path, or create the file."),
    "P038": (
        "A package has to know how to read such an address.",
        "Install the package for it, or use a path.",
    ),
    "P039": (
        "The service behind the driver would refuse the answer's form.",
        "Change the schema of the step, or bind another driver.",
    ),
    "P040": (
        "The other scenario may not be over yet.",
        "Add AFTER with the name of that scenario.",
    ),
    "P041": ("There is nothing to wait for.", "Name a parallel scenario that was started before."),
    "P042": ("The name does not say which of the calls is meant.", "Name the call by its AS name."),
    "P043": ("None of them could ever start.", "Remove one of the AFTER lines."),
    "P044": ("Only RUN starts a scenario beside the others.", "Call the scenario with RUN."),
    "P045": (
        "A binding is used by the driver whose contract it has.",
        "Name a binding whose contract the step asks for.",
    ),
    "P046": (
        "A scenario sees only the values that are given to it.",
        "Give each value of its NEEDS line.",
    ),
    "P047": (
        "The name and the value together say what was done.",
        "Give the line a name with AS, or ONCE a value.",
    ),
    "P048": (
        "The line would run without its secret.",
        "Define the variable where the executor runs its jobs.",
    ),
    "P049": (
        "Skein cannot tell whether the secrets of the run are there.",
        "Check that the platform of the executor answers.",
    ),
    "P050": (
        "The workers would not find the files of the run.",
        "Give [store] a url that they can reach.",
    ),
    "P051": ("The engine cannot run in that place.", "Correct the setting, or run without --on."),
    "P052": (
        "Skein cannot tell which package is meant.",
        "Name a binding of one of them with WITH.",
    ),
    "P053": (
        "SERVE starts what a service of the project describes.",
        "Add [services.<name>] to skein.toml.",
    ),
    "P054": ("A service runs only when BACKGROUND serves it.", "Add SERVE [<name>] to BACKGROUND."),
    "P055": (
        "A line uses a service by the contract of its driver.",
        "Correct the service, or the package it comes from.",
    ),
    "P056": (
        "Later lines read this output, also when the line has failed.",
        "Give the output in the step under OTHERWISE.",
    ),
    # what a line reads
    "D001": (
        "A line can read only what an earlier line gave.",
        "Read an output of an earlier line.",
    ),
    "D002": (
        "On another path through the flow there is no such value.",
        "Write ? after the name, or read it on that path only.",
    ),
    "D003": (
        "The step of that line does not give it.",
        "Read one of the outputs that the step declares.",
    ),
    "D004": ("The step says which type it takes.", "Give an output of that type."),
    "D005": ("The run may have failed before that line.", "Write ? after the name."),
    "D006": (
        "The variable of a PER line is known only inside its outline.",
        "Pass the value on with NEEDS.",
    ),
    "D007": ("Skein knows only a few facts about a run.", "Use one of them, such as {run.id}."),
    "D008": ("The project has no such setting.", "Add the key to [config] in skein.toml."),
    "D009": ("The step says which type it takes.", "Give a value of that type."),
    "D010": ("Only an output with keys has parts.", "Read the whole output."),
    "D011": ("A name alone does not say which output is meant.", "Write {<line>.<output>}."),
    "D012": (
        "Two scenarios can have a line of the same name.",
        "Put the name of the scenario before it.",
    ),
    "D013": (
        "Only the worker of a step reads the rows.",
        "Read the field in a step first, such as pick.",
    ),
    "D014": ("A part of a file has no fields.", "Give the whole part to a step."),
    "D015": (
        "A scenario with NEEDS sees only what it is given.",
        "Add the value to its NEEDS line.",
    ),
    # kinds
    "K001": ("BACKGROUND holds what goes on beside the lines.", "Move the line into the flow."),
    "K002": ("START decides whether the flow runs at all.", "Make START the first line."),
    "K003": ("Nothing may change before the run has begun.", "Use only capabilities that read."),
    "K004": ("There is no scenario to go to.", "Correct the name in [ ]."),
    "K005": (
        "A line that waits asks again and again.",
        "Use capabilities that are safe to repeat.",
    ),
    "K006": ("It watches the whole run.", "Move the line into BACKGROUND."),
    "K007": ("The event says when it is called.", "Name an event that Skein has."),
    "K008": (
        "Only before a step can a step still be stopped.",
        "Use step.before, or blocking=False.",
    ),
    "K009": ("Only RUN starts an outline.", "Add a line above it: RUN [<outline>]."),
    "K010": ("Only RUN starts an outline.", "Go to a SCENARIO that has the RUN line."),
    # packages, steps and runs
    "R001": ("There is nothing under this name.", _RUNS),
    "R002": ("Skein could not use it now.", "Correct it, then run the command again."),
    "R003": ("It cannot go on from here.", _RUNS),
    "R004": ("Skein cannot tell how to call the step.", "Correct the declaration of the step."),
    "R005": (
        "The project names something that cannot be built.",
        "Correct skein.toml, or the package it names.",
    ),
    "R006": ("What the run has written cannot be read.", "Start a new run with: skein run <flow>"),
    "R007": (
        "The package registers something that cannot be loaded.",
        "Correct the package, or install a version that fits.",
    ),
    "R008": (
        "The package was built for another interface of Skein.",
        "Install a version for this interface.",
    ),
    "R009": (
        "What the file keeps is then there twice, with two values.",
        "Put the shared code into a file whose name starts with _.",
    ),
    "R010": ("The answer cannot be checked before the run.", "Declare schemas on the step."),
    "R011": (
        "The schedule or the event of the line has no writer.",
        "Install a package that writes it.",
    ),
    "R012": ("Without it the file is not written.", "Correct the package, or remove it."),
    # settings
    "C001": (
        "skein.toml says what the project uses.",
        "Create or correct skein.toml in the project.",
    ),
    "C002": ("Skein does not know what to do with it.", "Correct the entry in skein.toml."),
    "C003": ("What it belongs to cannot start without it.", "Give the setting a value."),
    "C004": (
        "A secret in a file can be read by everyone who has the file.",
        "Remove it from the file and set it in the environment.",
    ),
    "C005": ("The setting says which values it takes.", "Write a value of its type."),
    "C006": (
        "A setting that nothing reads is often a typing error.",
        "Correct the name, or remove the setting.",
    ),
    "C007": ("The settings in it cannot be used.", "Correct the file."),
    "C008": ("Only the job of a step gets a secret.", "Read the secret in a step line."),
    "C009": (
        "Without a run store there is no place for the run.",
        "Correct [store] in skein.toml.",
    ),
    # lint
    "L001": (
        "The number says which Skein the package was built for.",
        "Set SKEIN_INTERFACE in __init__.py.",
    ),
    "L002": (
        "Two versions of one package say different things.",
        "Write the same version in both.",
    ),
    "L003": (
        "Skein finds a package by its entry points.",
        "Correct the entry points in pyproject.toml.",
    ),
    "L004": (
        "Another interface of Skein could break the package.",
        "Correct the versions of skein that it allows.",
    ),
    "L005": ("A person starts at README.md.", "Add README.md with a link to the wiki pages."),
    "L010": (
        "The test and the wiki page of a step follow the name of its file.",
        "Move each step into its own file.",
    ),
    "L011": (
        "The catalog and the wiki are made from it.",
        "Describe the step and its parameters, and add an example.",
    ),
    "L012": ("An example is copied into a flow.", "Correct the example or the pattern."),
    "L013": ("The type is how the plan checks the lines that read it.", "Use a type of docs/05."),
    "L014": ("A dry run needs a value for each output.", "Declare dry_outputs with each output."),
    "L015": (
        "The step could not be bound to a driver.",
        "Use a contract and a capability that exist.",
    ),
    "L016": ("Nothing shows that the step works.", "Add a test for the step."),
    "L020": (
        "The author of a step reads it to choose a capability.",
        "Add a doc string and the types.",
    ),
    "L021": (
        "A step could ask for what the driver does not do.",
        "Write every capability of the contract.",
    ),
    "L022": ("skein config shows it to the person who sets the value.", "Correct the setting."),
    "L023": (
        "Tests of steps use the answers in this file.",
        "Write the file with an answer for each capability.",
    ),
    "L024": (
        "A test with this fake would show something that cannot be.",
        "Correct the answers of the fake.",
    ),
    "L025": (
        "A driver that needs another one cannot be replaced alone.",
        "Let the step call both.",
    ),
    "L026": (
        "Who writes a step would need the library of the service.",
        "Import it in the implementation.",
    ),
    "L027": ("A line asks for a feature by the name in the contract.", "Correct the names."),
    "L028": ("Skein reads it itself, for every binding.", "Remove the setting."),
}

# Why a line failed, for each reason of a failure (docs/03).
FAILURES: dict[str, str] = {
    "failed": "The step says that it could not do it.",
    "error": "The step ended with an error.",
    "timeout": "The line took longer than it may.",
    "crashed": "The process of the step ended without an answer.",
    "vetoed": "A watcher said no before the line began.",
    "loop_cap": "The flow may go this way only so many times.",
    "too_many_failures": "More passes failed than the flow allows.",
    "all_passes_failed": "Not one pass was done.",
    "after_failed": "The line waits for a parallel scenario, and that one failed.",
    "input_changed": "The results would come from two versions of one file.",
    "interrupted": "The run was stopped before the line had ended.",
    "service_not_ready": "The line needs a service that did not start in time.",
    "service_failed": "The line needs a service that ended.",
    "fail_line": "The flow says FAIL here.",
    "rate_limit": "The other side takes no more calls for now.",
    "unavailable": "The other side does not answer.",
    "auth": "The other side does not accept the key.",
    "not_found": "The other side does not have it.",
    "invalid_request": "The other side does not take the call in this form.",
    "refusal": "The model did not want to answer.",
}
