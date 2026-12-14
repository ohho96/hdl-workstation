# gtkwave_top.tcl - open a dump with the design's top-level signals already in the wave view.
# Usage: gtkwave -S tools/gtkwave_top.tcl <dump.fst|.vcd|.ghw>
# Adds every signal at the shallowest hierarchy level of the design (the top module's
# ports and internal signals), clk and rst_n first, skips parameters (ALL_CAPS names)
# and cocotb helper scopes, re-joins buses that GHDL dumps as single bits, zooms to fit.

proc leaf {name} { return [lindex [split $name .] end] }

set names {}
set nfacs [gtkwave::getNumFacs]
for {set i 0} {$i < $nfacs} {incr i} {
    set name [gtkwave::getFacName $i]
    if {[string match -nocase "*cocotb*" $name]} { continue }
    lappend names $name
}

set min_depth 1000
foreach name $names {
    set depth [regexp -all {\.} $name]
    if {$depth > 0 && $depth < $min_depth} { set min_depth $depth }
}

# Group by signal: "x[3:0]" stays one entry; GHW bits "x[0]".."x[7]" become one group.
set order {}
array set bits {}
foreach name $names {
    if {[regexp -all {\.} $name] != $min_depth} { continue }
    if {[regexp {^(.*)\[(\d+)\]$} $name -> base idx]} {
        if {![info exists bits($base)]} { lappend order $base; set bits($base) {} }
        lappend bits($base) $idx
    } else {
        set base [regsub {\[\d+:\d+\]$} $name ""]
        if {[regexp {^[A-Z][A-Z0-9_]*$} [leaf $base]]} { continue }  ;# parameter/constant
        lappend order $name
    }
}

proc rank {name} {
    set l [string tolower [regsub {\[.*$} [leaf $name] ""]]
    if {$l eq "clk"} { return 0 }
    if {$l eq "rst_n" || $l eq "rst"} { return 1 }
    return 2
}
set order [lsort -command {apply {{a b} {
    set d [expr {[rank $a] - [rank $b]}]
    if {$d != 0} { return $d }
    return [string compare $a $b]
}}} $order]

set added 0
foreach sig $order {
    if {[info exists bits($sig)]} {
        # add MSB first, then combine the bits into one bus named after the signal
        set list {}
        foreach idx [lsort -integer -decreasing $bits($sig)] { lappend list "$sig\[$idx\]" }
        gtkwave::addSignalsFromList $list
        gtkwave::/Edit/UnHighlight_All
        gtkwave::highlightSignalsFromList $list
        gtkwave::/Edit/Combine_Down
        gtkwave::/Edit/UnHighlight_All
    } else {
        gtkwave::addSignalsFromList [list $sig]
    }
    incr added
}
gtkwave::/Time/Zoom/Zoom_Full

if {[info exists ::env(GTKWAVE_SELFTEST)]} {
    puts "GTKWAVE_SELFTEST traces=$added order=[join [lmap s $order {leaf $s}] { }]"
    gtkwave::/File/Quit
}
