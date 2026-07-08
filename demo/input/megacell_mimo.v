`timescale 1ns/10ps

// Multi-input multi-output megacell for pin_info.json validation.
//
// Expected functions:
//   Y0 = A & B           affected by {A, B}
//   Y1 = C ^ D           affected by {C, D}
//   Y2 = E & (A | C)     affected by {A, C, E}
//
// Expected "input_unaffected_outputs":
//   A: {Y1}           B: {Y1, Y2}       C: {Y0}
//   D: {Y0, Y2}       E: {Y0, Y1}
module MegaCell_mimo (
    Y0, Y1, Y2,
    A, B, C, D, E
);
    output Y0;
    output Y1;
    output Y2;
    input  A;
    input  B;
    input  C;
    input  D;
    input  E;

    wire n_or_ac;

    AND2x2_ASAP7_75t_R u_and_ab (.Y(Y0),      .A(A), .B(B));
    XOR2x1_ASAP7_75t_R u_xor_cd (.Y(Y1),      .A(C), .B(D));
    OR2x2_ASAP7_75t_R  u_or_ac  (.Y(n_or_ac), .A(A), .B(C));
    AND2x2_ASAP7_75t_R u_and_e  (.Y(Y2),      .A(n_or_ac), .B(E));
endmodule
