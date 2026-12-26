// traffic_light.sv - traffic lights for a crossing: a state machine with a timer.
//
// Interface
//   clk, rst_n : one clock domain; asynchronous active-low reset (starts all red)
//   ns_light   : north-south lamps {red, yellow, green}, exactly one is on
//   ew_light   : east-west lamps, same order
// Each *_CYCLES parameter is a duration in clock cycles, 1 to 256.
//
// FSM (each arrow is taken when the timer reaches 0):
//   NS_GREEN -> NS_YELLOW -> RED_TO_EW -> EW_GREEN -> EW_YELLOW -> RED_TO_NS -> NS_GREEN
// The two all-red states let the crossing clear before the other road gets green.
// Moore machine: the lamps depend only on the state.
`timescale 1ns/1ps
module traffic_light #(
  parameter int GREEN_CYCLES  = 8,
  parameter int YELLOW_CYCLES = 3,
  parameter int RED_CYCLES    = 2
) (
  input  logic       clk,
  input  logic       rst_n,
  output logic [2:0] ns_light,
  output logic [2:0] ew_light
);

  // The timer counts down to 0, so it is loaded with duration - 1
  localparam logic [7:0] T_GREEN  = 8'(GREEN_CYCLES - 1);
  localparam logic [7:0] T_YELLOW = 8'(YELLOW_CYCLES - 1);
  localparam logic [7:0] T_RED    = 8'(RED_CYCLES - 1);

  localparam logic [2:0] RED    = 3'b100;
  localparam logic [2:0] YELLOW = 3'b010;
  localparam logic [2:0] GREEN  = 3'b001;

  typedef enum logic [2:0] {
    S_NS_GREEN, S_NS_YELLOW, S_RED_TO_EW, S_EW_GREEN, S_EW_YELLOW, S_RED_TO_NS
  } state_t;

  state_t     state_q, state_d;
  logic [7:0] timer_q, timer_d;

  always_comb begin
    state_d = state_q;
    timer_d = timer_q - 8'd1;
    if (timer_q == 8'd0) begin
      case (state_q)
        S_NS_GREEN:  begin state_d = S_NS_YELLOW; timer_d = T_YELLOW; end
        S_NS_YELLOW: begin state_d = S_RED_TO_EW; timer_d = T_RED;    end
        S_RED_TO_EW: begin state_d = S_EW_GREEN;  timer_d = T_GREEN;  end
        S_EW_GREEN:  begin state_d = S_EW_YELLOW; timer_d = T_YELLOW; end
        S_EW_YELLOW: begin state_d = S_RED_TO_NS; timer_d = T_RED;    end
        S_RED_TO_NS: begin state_d = S_NS_GREEN;  timer_d = T_GREEN;  end
        default:     begin state_d = S_RED_TO_NS; timer_d = T_RED;    end
      endcase
    end
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      state_q <= S_RED_TO_NS;
      timer_q <= T_RED;
    end else begin
      state_q <= state_d;
      timer_q <= timer_d;
    end
  end

  always_comb begin
    ns_light = RED;
    ew_light = RED;
    case (state_q)
      S_NS_GREEN:  ns_light = GREEN;
      S_NS_YELLOW: ns_light = YELLOW;
      S_EW_GREEN:  ew_light = GREEN;
      S_EW_YELLOW: ew_light = YELLOW;
      default: begin
        ns_light = RED;
        ew_light = RED;
      end
    endcase
  end

`ifdef FORMAL
  // Rules for formal verification: hdl formal MOD=traffic_light (README, "Formal verification").
  // Simulators and synthesis never see this block.
  // FORMAL_PARAMS: GREEN_CYCLES=2 YELLOW_CYCLES=2 RED_CYCLES=1
  // FORMAL_DEPTH: 16
  logic f_past_valid = 1'b0;          // 0 in the first cycle, so $past() is only used once it has a value
  always @(posedge clk) f_past_valid <= 1'b1;
  initial assume (!rst_n);            // start in reset; after that, reset may come at any time

  always @(posedge clk) begin
    if (rst_n) begin
      // Safety first: at least one road is always red.
      a_one_road_red: assert (ns_light == RED || ew_light == RED);
      // Each road shows exactly one lamp (one bit of three).
      a_ns_one_lamp: assert (ns_light == RED || ns_light == YELLOW || ns_light == GREEN);
      a_ew_one_lamp: assert (ew_light == RED || ew_light == YELLOW || ew_light == GREEN);
      // Helper rule for the proof: the state register only holds the six real states.
      a_state_valid: assert (state_q <= S_RED_TO_NS);
    end
    if (f_past_valid && rst_n && $past(rst_n)) begin
      // Green is always followed by yellow, never straight by red.
      a_ns_yellow_after_green: assert (!($past(ns_light) == GREEN && ns_light == RED));
      a_ew_yellow_after_green: assert (!($past(ew_light) == GREEN && ew_light == RED));
    end
    // Goals: show inputs that reach each green and yellow phase.
    c_ns_green:  cover (rst_n && ns_light == GREEN);
    c_ns_yellow: cover (rst_n && ns_light == YELLOW);
    c_ew_green:  cover (rst_n && ew_light == GREEN);
    c_ew_yellow: cover (rst_n && ew_light == YELLOW);
  end
`endif

endmodule
