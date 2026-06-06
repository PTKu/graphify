// Sample SIMATIC-AX Structured Text fixture (IEC 61131-3 / AX OOP dialect)
USING AXOpen.Core;
USING AXOpen.Logging;

NAMESPACE AXOpen.Components
    (* Operating mode of a component *)
    TYPE PUBLIC
        eMode : INT (
            Idle := 0,
            Running := 1,
            Faulted := 2) := Idle;
    END_TYPE

    INTERFACE IComponent
        METHOD Run : BOOL END_METHOD
        METHOD GetMode : eMode END_METHOD
    END_INTERFACE

    {S7.extern=ReadWrite}
    CLASS PUBLIC AxoComponent EXTENDS AXOpen.Core.AxoObject IMPLEMENTS IComponent
        VAR PUBLIC
            Mode : eMode;
            _logger : AXOpen.Logging.IAxoLogger;
        END_VAR

        METHOD PUBLIC Run : BOOL
            VAR_INPUT
                inEnable : BOOL;
            END_VAR
            THIS.Configure();
            _logger.Info('run');
            Run := TRUE;
        END_METHOD

        METHOD PROTECTED Configure
            ;
        END_METHOD

        METHOD PUBLIC GetMode : eMode
            GetMode := Mode;
        END_METHOD
    END_CLASS

    FUNCTION CalculateChecksum : DINT
        VAR_INPUT
            inData : DINT;
        END_VAR
        CalculateChecksum := inData + 1;
    END_FUNCTION
END_NAMESPACE
